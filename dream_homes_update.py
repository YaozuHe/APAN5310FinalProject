# =====================================================================
# APAN 5310 - Group 7 - Final Project
# Dream Homes NYC - monthly update (incremental ETL)
#
# DOF publishes a new Rolling Sales file for each borough every month. Each file
# covers the last 12 months, so most of its rows are already in our database.
# This script adds only what is new, without dropping anything:
#
#   1. Extract   : read the new files (downloaded from nyc.gov, or put in new_data/)
#   2. Transform : same cleaning rules as the full load (etl_common.py)
#   3. Compare   : a sale is identified by borough + block + lot + apartment + date + price.
#                  Rows whose key is already in the database are skipped. If a key appears
#                  more often in the file than in the database (e.g. several units of a
#                  portfolio deal), only the extra rows are added.
#   4. Load      : new neighborhoods, tax subclasses, categories, building classes and lots
#                  get the next free id; existing lots get their "present" values updated;
#                  new sales are inserted with a new load_id (table data_load).
#   5. Refresh   : the dashboard materialized views, so Metabase shows the new data.
#
# Everything from step 4 runs in one transaction: if anything fails, nothing is changed.
#
# Run:
#   python dream_homes_update.py              use the files in new_data/
#   python dream_homes_update.py --download   download the latest files from nyc.gov first
#   python dream_homes_update.py --dry-run    show what would be added, change nothing
# =====================================================================

import argparse
import os
import sys

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

from etl_common import (AGENTS, HERE, clean, connection_url, find_files, read_rolling_sales,
                        refresh_dashboard_views, tax_lot_columns, tax_lot_rows)

NEW_DATA = os.path.join(HERE, 'new_data')
DOF_URL = 'https://www.nyc.gov/assets/finance/downloads/pdf/rolling_sales/rollingsales_{}.xlsx'
BOROUGH_FILES = ['manhattan', 'bronx', 'brooklyn', 'queens', 'statenisland']

parser = argparse.ArgumentParser(description='Add new DOF rolling sales to dream_homes')
parser.add_argument('--download', action='store_true', help='download the latest files from nyc.gov')
parser.add_argument('--folder', default=NEW_DATA, help='folder with rollingsales_*.xlsx files')
parser.add_argument('--dry-run', action='store_true', help='only report, do not change the database')
args = parser.parse_args()


def step(title):
    print(f'\n--- {title} ---')


# %% 1. Extract ------------------------------------------------------------
if args.download:
    import requests
    step('Downloading the latest DOF Rolling Sales files')
    os.makedirs(args.folder, exist_ok=True)
    for name in BOROUGH_FILES:
        try:
            r = requests.get(DOF_URL.format(name), timeout=120,
                             headers={'User-Agent': 'Mozilla/5.0 (APAN5310 class project)'})
            r.raise_for_status()
            if not r.content.startswith(b'PK'):              # .xlsx files are zip archives
                raise ValueError('the response is not an Excel file')
        except Exception as e:
            sys.exit(f'Could not download rollingsales_{name}.xlsx ({e}).\n'
                     'Download the five Excel files by hand from\n'
                     'https://www.nyc.gov/site/finance/property/property-rolling-sales-data.page\n'
                     f'put them in {args.folder} and run: python dream_homes_update.py')
        with open(os.path.join(args.folder, f'rollingsales_{name}.xlsx'), 'wb') as f:
            f.write(r.content)
        print(f'rollingsales_{name}.xlsx  {len(r.content) / 1e6:.1f} MB')

files = find_files(args.folder)
if not files:
    sys.exit(f'No rollingsales_*.xlsx files in {args.folder}. '
             'Put the new DOF files there, or run with --download.')

step('Reading new files')
df = clean(read_rolling_sales(files))
print(f'{len(files)} files, {len(df):,} rows, sales from {df["SALE DATE"].min():%Y-%m-%d} '
      f'to {df["SALE DATE"].max():%Y-%m-%d}')

engine = create_engine(connection_url())


def query(conn, stmt, **params):
    result = conn.execute(text(stmt), params)
    return pd.DataFrame(result.fetchall(), columns=list(result.keys()))


# %% 2. Compare with what is already loaded ----------------------------------
# Key of a sale. A key can legitimately repeat (several co-op units of one deal with
# no apartment number), so each copy is numbered: (key, 1), (key, 2), ...
KEY = ['borough_id', 'block', 'lot', 'apt', 'sale_date', 'price_cents']

df['borough_id'] = df['BOROUGH']
df['block'] = df['BLOCK']
df['lot'] = df['LOT']
df['apt'] = df['UNIT'].fillna('').astype(str).str.strip()
df['sale_date'] = df['SALE DATE'].dt.date
df['price_cents'] = (df['SALE PRICE'] * 100).round().astype('int64')
df['copy_no'] = df.groupby(KEY).cumcount()

with engine.connect() as conn:
    existing = query(conn, """
        SELECT t.borough_id, t.block, t.lot,
               COALESCE(s.apartment_number, '')        AS apt,
               s.sale_date,
               CAST(ROUND(s.sale_price * 100) AS bigint) AS price_cents
        FROM sale s
        JOIN tax_lot t ON s.tax_lot_id = t.tax_lot_id;""")
existing['copy_no'] = existing.groupby(KEY).cumcount()
existing['in_db'] = True

df = df.merge(existing, on=KEY + ['copy_no'], how='left')
new = df[df['in_db'].isna()].copy()

step('Comparison')
print(f'rows in files          {len(df):>8,}')
print(f'already in database    {len(df) - len(new):>8,}')
print(f'new sales to add       {len(new):>8,}')
if len(new):
    print(new.groupby(new['SALE DATE'].dt.to_period('M')).size()
             .rename('new sales by month').to_string())

if args.dry_run:
    print('\nDry run: nothing was changed.')
    sys.exit(0)


# %% 3. Load (one transaction) -------------------------------------------------
def next_id(conn, table, column):
    return int(conn.execute(text(f'SELECT COALESCE(MAX({column}), 0) + 1 FROM {table};')).scalar())


def insert(conn, frame, table):
    if len(frame):
        frame.to_sql(table, conn, if_exists='append', index=False, method='multi', chunksize=5000)
    print(f'{table:<25} {len(frame):>7,} new rows')


with engine.begin() as conn:
    step('Loading')

    # 3.1 data_load: one row for this run
    load_id = next_id(conn, 'data_load', 'load_id')
    insert(conn, pd.DataFrame({'load_id': [load_id], 'load_type': ['update'],
                               'file_names': [', '.join(os.path.basename(f) for f in files)],
                               'loaded_at': [pd.Timestamp.now().floor('s')],
                               'rows_in_files': [len(df)], 'new_sales': [len(new)]}), 'data_load')

    # 3.2 neighborhood: new (name, borough) pairs get the next ids
    hoods = query(conn, 'SELECT neighborhood_id, neighborhood_name, borough_id FROM neighborhood;')
    pairs = df[['NEIGHBORHOOD', 'BOROUGH']].drop_duplicates().rename(
        columns={'NEIGHBORHOOD': 'neighborhood_name', 'BOROUGH': 'borough_id'})
    add = pairs.merge(hoods, on=['neighborhood_name', 'borough_id'], how='left')
    add = add[add['neighborhood_id'].isna()].sort_values(['borough_id', 'neighborhood_name'])
    add['neighborhood_id'] = range(next_id(conn, 'neighborhood', 'neighborhood_id'),
                                   next_id(conn, 'neighborhood', 'neighborhood_id') + len(add))
    insert(conn, add[['neighborhood_id', 'neighborhood_name', 'borough_id']], 'neighborhood')
    hoods = pd.concat([hoods, add], ignore_index=True)
    df = df.merge(hoods.rename(columns={'neighborhood_name': 'NEIGHBORHOOD', 'borough_id': 'BOROUGH'}),
                  on=['NEIGHBORHOOD', 'BOROUGH'], how='left')

    # 3.3 tax_subclass
    known = set(query(conn, 'SELECT tax_subclass_code FROM tax_subclass;')['tax_subclass_code'])
    codes = sorted(set(df['TAX CLASS AT PRESENT'].dropna()) - known)
    insert(conn, pd.DataFrame({'tax_subclass_code': codes, 'tax_class_code': [c[0] for c in codes]}),
           'tax_subclass')

    # 3.4 building_class_category: a known category must keep its tax class
    cats = query(conn, 'SELECT category_code, tax_class_code FROM building_class_category;')
    file_cats = pd.DataFrame({'category_code': df['category_code'], 'category_name': df['category_name'],
                              'tax_class_code': df['TAX CLASS AT TIME OF SALE'].astype(str)}
                             ).drop_duplicates('category_code')
    check = file_cats.merge(cats, on='category_code', suffixes=('', '_db'))
    if (check['tax_class_code'] != check['tax_class_code_db']).any():
        raise ValueError('A building class category changed tax class:\n' + check.to_string())
    insert(conn, file_cats[~file_cats['category_code'].isin(cats['category_code'])], 'building_class_category')

    # 3.5 building_class
    classes = set(query(conn, 'SELECT building_class_code FROM building_class;')['building_class_code'])
    file_classes = (df[['BUILDING CLASS AT TIME OF SALE', 'category_code']].drop_duplicates(
                        'BUILDING CLASS AT TIME OF SALE')
                    .rename(columns={'BUILDING CLASS AT TIME OF SALE': 'building_class_code'}))
    insert(conn, file_classes[~file_classes['building_class_code'].isin(classes)], 'building_class')
    classes |= set(file_classes['building_class_code'])

    # 3.6 tax_lot: insert new lots, refresh the "present" values of lots in the files
    lots = tax_lot_rows(df)
    lot_values = tax_lot_columns(lots)
    lot_values.insert(3, 'neighborhood_id', lots['neighborhood_id'].astype('int64'))
    # a present building class that was never seen at a sale has no category yet -> leave empty
    unknown = ~lot_values['building_class_code_present'].isin(classes)
    lot_values.loc[unknown, 'building_class_code_present'] = pd.NA

    db_lots = query(conn, 'SELECT tax_lot_id, borough_id, block, lot FROM tax_lot;')
    lot_values = lot_values.merge(db_lots, on=['borough_id', 'block', 'lot'], how='left')
    new_lots = lot_values[lot_values['tax_lot_id'].isna()].copy()
    first = next_id(conn, 'tax_lot', 'tax_lot_id')
    new_lots['tax_lot_id'] = range(first, first + len(new_lots))
    insert(conn, new_lots[['tax_lot_id'] + [c for c in new_lots.columns if c != 'tax_lot_id']], 'tax_lot')

    old_lots = lot_values[lot_values['tax_lot_id'].notna()].copy()
    old_lots['tax_lot_id'] = old_lots['tax_lot_id'].astype('int64')
    conn.execute(text('CREATE TEMP TABLE lot_update (LIKE tax_lot) ON COMMIT DROP;'))
    old_lots[['tax_lot_id', 'borough_id', 'block', 'lot', 'neighborhood_id', 'street_address',
              'zip_code', 'year_built', 'land_square_feet', 'gross_square_feet', 'residential_units',
              'commercial_units', 'tax_subclass_code_present', 'building_class_code_present']
             ].to_sql('lot_update', conn, if_exists='append', index=False, method='multi', chunksize=5000)
    updated = conn.execute(text("""
        UPDATE tax_lot t
        SET neighborhood_id             = u.neighborhood_id,
            street_address              = u.street_address,
            zip_code                    = u.zip_code,
            year_built                  = u.year_built,
            land_square_feet            = u.land_square_feet,
            gross_square_feet           = u.gross_square_feet,
            residential_units           = u.residential_units,
            commercial_units            = u.commercial_units,
            tax_subclass_code_present   = u.tax_subclass_code_present,
            building_class_code_present = u.building_class_code_present
        FROM lot_update u
        WHERE t.tax_lot_id = u.tax_lot_id
          AND (t.neighborhood_id, t.street_address, t.zip_code, t.year_built, t.land_square_feet,
               t.gross_square_feet, t.residential_units, t.commercial_units,
               t.tax_subclass_code_present, t.building_class_code_present)
              IS DISTINCT FROM
              (u.neighborhood_id, u.street_address, u.zip_code, u.year_built, u.land_square_feet,
               u.gross_square_feet, u.residential_units, u.commercial_units,
               u.tax_subclass_code_present, u.building_class_code_present);""")).rowcount
    print(f'{"tax_lot (values updated)":<25} {updated:>7,} rows')

    all_lots = pd.concat([db_lots, new_lots[['tax_lot_id', 'borough_id', 'block', 'lot']]])
    new = new.merge(all_lots.rename(columns={'borough_id': 'BOROUGH', 'block': 'BLOCK', 'lot': 'LOT'}),
                    on=['BOROUGH', 'BLOCK', 'LOT'], how='left')

    # 3.7 lot_building_class: building class of the lot on each new sale date
    lbc = query(conn, 'SELECT tax_lot_id, effective_date, building_class_code FROM lot_building_class;')
    pairs = (new[['tax_lot_id', 'sale_date', 'BUILDING CLASS AT TIME OF SALE']].drop_duplicates()
             .rename(columns={'sale_date': 'effective_date',
                              'BUILDING CLASS AT TIME OF SALE': 'building_class_code'}))
    pairs = pairs.merge(lbc, on=['tax_lot_id', 'effective_date'], how='left', suffixes=('', '_db'))
    clash = pairs['building_class_code_db'].notna() & (pairs['building_class_code'] != pairs['building_class_code_db'])
    if clash.any():
        print(f'note: {int(clash.sum())} lot/date pairs already have a different building class; '
              'the existing class is kept')
    insert(conn, pairs[pairs['building_class_code_db'].isna()]
           .drop_duplicates(['tax_lot_id', 'effective_date'])
           [['tax_lot_id', 'effective_date', 'building_class_code']], 'lot_building_class')

    # 3.8 sale: made-up agent (seeded by load id so a run can be repeated), next sale ids
    agent_ids = query(conn, 'SELECT agent_id, first_name, last_name FROM agent;')
    agent_ids = dict(zip(agent_ids['first_name'] + ' ' + agent_ids['last_name'], agent_ids['agent_id']))
    new = new.sort_values(['tax_lot_id', 'SALE DATE'], kind='stable').reset_index(drop=True)
    first = next_id(conn, 'sale', 'sale_id')
    sale = pd.DataFrame({
        'sale_id': range(first, first + len(new)),
        'tax_lot_id': new['tax_lot_id'].astype('int64'),
        'apartment_number': new['UNIT'],
        'sale_price': new['SALE PRICE'],
        'sale_date': new['sale_date'],
        'agent_id': [agent_ids[a] for a in np.random.default_rng(5310 + load_id).choice(AGENTS, len(new))],
        'load_id': load_id})
    insert(conn, sale, 'sale')


# %% 4. Refresh dashboard views and report --------------------------------------
step('Refreshing dashboard views')
raw = engine.raw_connection()
cur = raw.cursor()
refreshed = refresh_dashboard_views(cur)
raw.commit()
cur.close()
raw.close()
print('refreshed:', ', '.join(refreshed) if refreshed else 'none (performance_access.sql not run yet)')

with engine.connect() as conn:
    print(query(conn, """
        SELECT load_id, load_type, loaded_at, rows_in_files, new_sales
        FROM data_load ORDER BY load_id;""").to_string(index=False))
    summary = query(conn, """
        SELECT COUNT(*) AS sales, MIN(sale_date) AS first_sale, MAX(sale_date) AS last_sale
        FROM sale;""").iloc[0]
print(f"\nDatabase now holds {summary['sales']:,} sales "
      f"({summary['first_sale']} to {summary['last_sale']}).")
