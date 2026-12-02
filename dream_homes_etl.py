# =====================================================================
# APAN 5310 - Group 7 - Project Checkpoint 4
# Dream Homes NYC - ETL script (Python)
# Team: Jiayu Shi, Tianyang Gu, Yaozu He, Shaobo Shi
#
#   Extract   : the five NYC Department of Finance Rolling Sales files
#               (rollingsales_manhattan/bronx/brooklyn/queens/statenisland.xlsx)
#   Transform : clean values, split the flat file into our 11 tables (3NF),
#               add the made-up agent names
#   Load      : write the tables to PostgreSQL, parent tables before child tables
#   Validate  : compare row counts and totals in the database with the source files
#
# Packages: pandas, sqlalchemy, psycopg2, openpyxl (to read .xlsx)
# Tested with pandas 3.0 + SQLAlchemy 2.1. Note: pandas 2.2 and later need SQLAlchemy 2.x
# for to_sql(); the queries use text(), so the script also runs on SQLAlchemy 1.4 with an
# older pandas.
#
# Before running: create an empty database called dream_homes (e.g. in pgAdmin)
# and put this script, dream_homes_schema.sql and a folder "data" with the
# five Excel files in the same place.
# =====================================================================

import glob
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text


# %% 0. Settings and connection ---------------------------------------
DATA_FOLDER = './data'
SCHEMA_FILE = 'dream_homes_schema.sql'

# "+psycopg2" names the driver explicitly (newer SQLAlchemy defaults to psycopg 3)
conn_url = 'postgresql+psycopg2://postgres:pwd4APAN5310@localhost/dream_homes'
engine = create_engine(conn_url)


def run_query(stmt):
    """Run a SELECT and return the result as a DataFrame (Module 8 pattern)."""
    with engine.connect() as connection:
        result = connection.execute(text(stmt))
        return pd.DataFrame(result.fetchall(), columns=result.keys())


def load_table(df, table_name):
    """Append a DataFrame to an existing table."""
    df.to_sql(table_name, engine, if_exists='append', index=False,
              method='multi', chunksize=5000)
    print(f'{table_name:<25} {len(df):>7,} rows loaded')


# %% 1. Create the tables ---------------------------------------------
# Drop everything first so the script can be re-run from scratch.
reset_stmt = """
    DROP VIEW IF EXISTS market_sale, sale_detail CASCADE;
    DROP TABLE IF EXISTS sale_price_audit, sale, agent, lot_building_class, tax_lot,
                         building_class, building_class_category, tax_subclass,
                         tax_class, neighborhood, borough CASCADE;
    DROP FUNCTION IF EXISTS set_null_apartment(), log_sale_price_change();
"""
with open(SCHEMA_FILE) as f:
    schema_stmt = f.read()

# The schema file is sent through a plain psycopg2 cursor: it holds several statements,
# plpgsql functions and a '%' (LIKE pattern) that SQLAlchemy would read as a parameter.
raw = engine.raw_connection()
cursor = raw.cursor()
cursor.execute(reset_stmt)
cursor.execute(schema_stmt)                       # tables, triggers and views from Checkpoint 3
raw.commit()
cursor.close()
raw.close()
print('Schema created')


# %% 2. Extract: read and stack the five borough files -----------------
# Each file has 4 lines of notes above the header, so the header is row 5 (header=4).
files = sorted(glob.glob(f'{DATA_FOLDER}/*rollingsales_*.xlsx'))
df = pd.concat([pd.read_excel(f, header=4) for f in files], ignore_index=True)
print(f'{len(files)} files, {df.shape[0]:,} rows, {df.shape[1]} columns')


# %% 3. Transform: clean the flat file ----------------------------------
# 3.1 Column names and text values carry extra spaces in the source files
df.columns = [c.strip() for c in df.columns]
text_cols = ['NEIGHBORHOOD', 'BUILDING CLASS CATEGORY', 'ADDRESS', 'APARTMENT NUMBER',
             'TAX CLASS AT PRESENT', 'BUILDING CLASS AT PRESENT', 'BUILDING CLASS AT TIME OF SALE']
for c in text_cols:
    df[c] = df[c].astype('string').str.strip()

# Fixed row order so IDs and agent assignment are the same every run
df = df.sort_values(['BOROUGH', 'NEIGHBORHOOD', 'BLOCK', 'LOT', 'SALE DATE'],
                    kind='stable').reset_index(drop=True)

# 3.2 Co-op sales put the apartment in the address ("150 WEST 55TH STREET, 5A").
#     Split it: the street belongs to the tax lot, the unit belongs to the sale.
parts = df['ADDRESS'].str.extract(r'^(.*?),\s*(.+)$')
df['STREET ADDRESS'] = parts[0].fillna(df['ADDRESS']).str.strip()
df['UNIT'] = df['APARTMENT NUMBER'].fillna(parts[1].str.strip())

# 3.3 Values that mean "missing" in the source become NULL
df['YEAR BUILT'] = df['YEAR BUILT'].where(df['YEAR BUILT'] >= 1600)          # e.g. 0 or 35
df['ZIP CODE'] = df['ZIP CODE'].where(df['ZIP CODE'] > 0)
df['LAND SQUARE FEET'] = df['LAND SQUARE FEET'].where(df['LAND SQUARE FEET'] > 0)
df['GROSS SQUARE FEET'] = df['GROSS SQUARE FEET'].where(df['GROSS SQUARE FEET'] > 0)

# 3.4 Made-up agents (the only non-source data), fixed seed so results repeat
agents = ['Emily Carter', 'Daniel Brooks', 'Sophia Martinez', 'Michael Chen', 'Olivia Bennett',
          'James Rivera', 'Ava Thompson', 'Ethan Patel', 'Grace Kim', 'Lucas Moreno']
df['AGENT NAME'] = np.random.default_rng(5310).choice(agents, len(df))


# %% 4. Load: lookup tables first ---------------------------------------
# 4.1 borough (DOF borough codes)
borough = pd.DataFrame({'borough_id': [1, 2, 3, 4, 5],
                        'borough_name': ['Manhattan', 'Bronx', 'Brooklyn', 'Queens', 'Staten Island']})
load_table(borough, 'borough')

# 4.2 neighborhood: unique (name, borough) pairs -> incrementing id -> map id back to df
neighborhood = (df[['NEIGHBORHOOD', 'BOROUGH']].drop_duplicates()
                .sort_values(['BOROUGH', 'NEIGHBORHOOD']).reset_index(drop=True))
neighborhood.insert(0, 'neighborhood_id', range(1, len(neighborhood) + 1))
load_table(neighborhood.rename(columns={'NEIGHBORHOOD': 'neighborhood_name',
                                        'BOROUGH': 'borough_id'}), 'neighborhood')
df = df.merge(neighborhood, on=['NEIGHBORHOOD', 'BOROUGH'], how='left')

# 4.3 tax_class (definitions from the DOF glossary of property sales terms)
tax_class = pd.DataFrame({
    'tax_class_code': ['1', '2', '3', '4'],
    'description': [
        'Most residential property of up to three units, residential vacant land, '
        'and most condominiums of not more than three stories',
        'All other property that is primarily residential, such as cooperatives and condominiums',
        'Property with equipment owned by a gas, telephone or electric company',
        'All other properties, such as offices, factories, warehouses and garage buildings']})
load_table(tax_class, 'tax_class')

# 4.4 tax_subclass: codes seen in TAX CLASS AT PRESENT; the first character is the main class
subclasses = sorted(df['TAX CLASS AT PRESENT'].dropna().unique())
tax_subclass = pd.DataFrame({'tax_subclass_code': subclasses,
                             'tax_class_code': [s[0] for s in subclasses]})
load_table(tax_subclass, 'tax_subclass')

# 4.5 building_class_category: "01 ONE FAMILY DWELLINGS" -> code '01' + name.
#     The category also fixes the tax class at time of sale (checked below).
cat = df['BUILDING CLASS CATEGORY'].str.extract(r'^(\d{2})\s+(.*)$')
cat.columns = ['category_code', 'category_name']
cat['tax_class_code'] = df['TAX CLASS AT TIME OF SALE'].astype(str)
df['category_code'] = cat['category_code']
category = cat.drop_duplicates().sort_values('category_code').reset_index(drop=True)
assert category['category_code'].is_unique, 'A category has more than one tax class'
load_table(category, 'building_class_category')

# 4.6 building_class: each class code belongs to exactly one category (checked)
building_class = (df[['BUILDING CLASS AT TIME OF SALE', 'category_code']].drop_duplicates()
                  .rename(columns={'BUILDING CLASS AT TIME OF SALE': 'building_class_code'})
                  .sort_values('building_class_code').reset_index(drop=True))
assert building_class['building_class_code'].is_unique, 'A building class has more than one category'
load_table(building_class, 'building_class')


# %% 5. Load: tax_lot ----------------------------------------------------
# One row per borough + block + lot. If the same lot appears in several sales,
# its descriptive values are taken from the most recent sale.
lot_key = ['BOROUGH', 'BLOCK', 'LOT']
lots = (df.sort_values('SALE DATE', kind='stable')
          .groupby(lot_key, as_index=False).tail(1)
          .sort_values(lot_key).reset_index(drop=True))
lots['tax_lot_id'] = range(1, len(lots) + 1)

tax_lot = pd.DataFrame({
    'tax_lot_id': lots['tax_lot_id'],
    'borough_id': lots['BOROUGH'],
    'block': lots['BLOCK'],
    'lot': lots['LOT'],
    'neighborhood_id': lots['neighborhood_id'],
    'street_address': lots['STREET ADDRESS'],
    'zip_code': lots['ZIP CODE'].astype('Int64').astype('string').str.zfill(5),
    'year_built': lots['YEAR BUILT'].astype('Int64'),
    'land_square_feet': lots['LAND SQUARE FEET'].astype('Int64'),
    'gross_square_feet': lots['GROSS SQUARE FEET'].astype('Int64'),
    'residential_units': lots['RESIDENTIAL UNITS'].astype('Int64'),
    'commercial_units': lots['COMMERCIAL UNITS'].astype('Int64'),
    'tax_subclass_code_present': lots['TAX CLASS AT PRESENT'],
    'building_class_code_present': lots['BUILDING CLASS AT PRESENT']})
load_table(tax_lot, 'tax_lot')

df = df.merge(lots[lot_key + ['tax_lot_id']], on=lot_key, how='left')


# %% 6. Load: lot_building_class -----------------------------------------
# Building class at time of sale depends on the lot and the date, not on the sale
lot_building_class = (df[['tax_lot_id', 'SALE DATE', 'BUILDING CLASS AT TIME OF SALE']]
                      .drop_duplicates()
                      .rename(columns={'SALE DATE': 'effective_date',
                                       'BUILDING CLASS AT TIME OF SALE': 'building_class_code'}))
assert not lot_building_class.duplicated(['tax_lot_id', 'effective_date']).any(), \
    'Same lot and date with two building classes'
lot_building_class['effective_date'] = lot_building_class['effective_date'].dt.date
load_table(lot_building_class, 'lot_building_class')


# %% 7. Load: agent and sale -----------------------------------------------
agent = pd.DataFrame({'agent_id': range(1, len(agents) + 1),
                      'first_name': [a.split()[0] for a in agents],
                      'last_name': [a.split()[1] for a in agents]})
load_table(agent, 'agent')
df['agent_id'] = df['AGENT NAME'].map(dict(zip(agents, agent['agent_id'])))

df = df.sort_values(['tax_lot_id', 'SALE DATE'], kind='stable').reset_index(drop=True)
sale = pd.DataFrame({'sale_id': range(1, len(df) + 1),
                     'tax_lot_id': df['tax_lot_id'],
                     'apartment_number': df['UNIT'],
                     'sale_price': df['SALE PRICE'],
                     'sale_date': df['SALE DATE'].dt.date,
                     'agent_id': df['agent_id']})
load_table(sale, 'sale')


# %% 8. Validate: compare the database with the source files ---------------
checks = []

def check(name, db_value, source_value):
    status = 'PASS' if db_value == source_value else 'FAIL'
    checks.append({'check': name, 'database': db_value, 'source': source_value, 'status': status})

# 8.1 Every source row is one sale; every lot and neighborhood is present
counts = run_query("""
    SELECT (SELECT COUNT(*) FROM sale)         AS sales,
           (SELECT COUNT(*) FROM tax_lot)      AS lots,
           (SELECT COUNT(*) FROM neighborhood) AS neighborhoods;
""").iloc[0]
check('sales = source rows', int(counts['sales']), len(df))
check('tax lots = unique borough/block/lot', int(counts['lots']), len(df[lot_key].drop_duplicates()))
check('neighborhoods = unique name/borough', int(counts['neighborhoods']),
      len(df[['NEIGHBORHOOD', 'BOROUGH']].drop_duplicates()))

# 8.2 Total sale value matches
total = run_query('SELECT SUM(sale_price) AS total FROM sale;').iloc[0]['total']
check('total sale price', int(total), int(df['SALE PRICE'].sum()))

# 8.3 Sales per borough match (joins sale -> tax_lot -> borough)
by_borough = run_query("""
    SELECT b.borough_id, COUNT(*) AS n
    FROM sale s
    JOIN tax_lot t ON s.tax_lot_id = t.tax_lot_id
    JOIN borough b ON t.borough_id = b.borough_id
    GROUP BY b.borough_id ORDER BY b.borough_id;
""")
source_borough = df['BOROUGH'].value_counts().sort_index()
for _, row in by_borough.iterrows():
    check(f"sales in borough {row['borough_id']}", int(row['n']),
          int(source_borough[row['borough_id']]))

# 8.4 Tax class at time of sale, rebuilt through the category table, matches the source column
by_tax = run_query("""
    SELECT tax_class_at_sale, COUNT(*) AS n
    FROM sale_detail GROUP BY tax_class_at_sale ORDER BY tax_class_at_sale;
""")
source_tax = df['TAX CLASS AT TIME OF SALE'].astype(str).value_counts()
for _, row in by_tax.iterrows():
    check(f"sales with tax class {row['tax_class_at_sale']}", int(row['n']),
          int(source_tax[row['tax_class_at_sale']]))

# 8.5 Building class at time of sale matches row by row
db_class = run_query("""
    SELECT sale_id, building_class_at_sale FROM sale_detail ORDER BY sale_id;
""")
mismatch = int((np.asarray(db_class['building_class_at_sale'], dtype=str)
                != np.asarray(df['BUILDING CLASS AT TIME OF SALE'], dtype=str)).sum())
check('building class at sale mismatches', mismatch, 0)

result = pd.DataFrame(checks)
print(result.to_string(index=False))
print('\nAll checks passed' if (result['status'] == 'PASS').all() else '\nSome checks FAILED')


# %% 9. Sample business query: average market price by borough and category --
print(run_query("""
    SELECT borough_name,
           building_class_category,
           COUNT(*)                 AS sales,
           ROUND(AVG(sale_price))   AS avg_price
    FROM market_sale
    WHERE building_class_category LIKE '01%'
       OR building_class_category LIKE '13%'
    GROUP BY borough_name, building_class_category
    ORDER BY borough_name, building_class_category;
""").to_string(index=False))
