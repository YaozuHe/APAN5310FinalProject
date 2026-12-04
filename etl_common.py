# =====================================================================
# APAN 5310 - Group 7 - Final Project
# Dream Homes NYC - shared Extract + Transform steps
#
# Used by both dream_homes_etl.py (first full load) and dream_homes_update.py
# (monthly updates), so new files are cleaned exactly like the original ones.
# =====================================================================

import glob
import json
import os
from urllib.parse import quote_plus

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))

# Made-up agents (the only non-source data)
AGENTS = ['Emily Carter', 'Daniel Brooks', 'Sophia Martinez', 'Michael Chen', 'Olivia Bennett',
          'James Rivera', 'Ava Thompson', 'Ethan Patel', 'Grace Kim', 'Lucas Moreno']


def connection_url():
    """Database login: db_config.json (written by run_setup.py) or the course default."""
    cfg = {'user': 'postgres', 'password': 'pwd4APAN5310', 'host': 'localhost',
           'port': 5432, 'dbname': 'dream_homes'}
    path = os.path.join(HERE, 'db_config.json')
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            cfg.update(json.load(f))
    return (f"postgresql+psycopg2://{quote_plus(cfg['user'])}:{quote_plus(cfg['password'])}"
            f"@{cfg['host']}:{cfg['port']}/{cfg['dbname']}")


def find_files(folder):
    return sorted(glob.glob(os.path.join(folder, '*rollingsales_*.xlsx')))


def read_rolling_sales(files):
    """Extract: read and stack DOF Rolling Sales files.
    The files have a few lines of notes above the header; the header row is found by
    looking for the BOROUGH column, so a newer file with a different number of note
    lines still reads correctly."""
    frames = []
    for f in files:
        top = pd.read_excel(f, header=None, nrows=20)
        header_row = next(i for i, row in top.iterrows()
                          if 'BOROUGH' in [str(v).strip().upper() for v in row.values])
        part = pd.read_excel(f, header=header_row)
        part.columns = [str(c).strip().upper() for c in part.columns]
        part = part.dropna(subset=['BOROUGH'])
        frames.append(part)
    return pd.concat(frames, ignore_index=True)


def clean(df):
    """Transform: the cleaning rules from Checkpoint 4."""
    # Text values carry extra spaces in the source files
    text_cols = ['NEIGHBORHOOD', 'BUILDING CLASS CATEGORY', 'ADDRESS', 'APARTMENT NUMBER',
                 'TAX CLASS AT PRESENT', 'BUILDING CLASS AT PRESENT', 'BUILDING CLASS AT TIME OF SALE']
    for c in text_cols:
        df[c] = df[c].astype('string').str.strip()
    df['APARTMENT NUMBER'] = df['APARTMENT NUMBER'].replace('', pd.NA)
    for c in ['BOROUGH', 'BLOCK', 'LOT', 'TAX CLASS AT TIME OF SALE']:
        df[c] = pd.to_numeric(df[c]).astype('int64')
    df['SALE PRICE'] = pd.to_numeric(df['SALE PRICE'])
    df['SALE DATE'] = pd.to_datetime(df['SALE DATE'])

    # Fixed row order so IDs and agent assignment are the same every run
    df = df.sort_values(['BOROUGH', 'NEIGHBORHOOD', 'BLOCK', 'LOT', 'SALE DATE'],
                        kind='stable').reset_index(drop=True)

    # Co-op sales put the apartment in the address ("150 WEST 55TH STREET, 5A").
    # The street belongs to the tax lot, the unit belongs to the sale.
    parts = df['ADDRESS'].str.extract(r'^(.*?),\s*(.+)$')
    df['STREET ADDRESS'] = parts[0].fillna(df['ADDRESS']).str.strip()
    df['UNIT'] = df['APARTMENT NUMBER'].fillna(parts[1].str.strip())

    # Values that mean "missing" in the source become NULL
    for c in ['YEAR BUILT', 'ZIP CODE', 'LAND SQUARE FEET', 'GROSS SQUARE FEET']:
        df[c] = pd.to_numeric(df[c], errors='coerce')
    df['YEAR BUILT'] = df['YEAR BUILT'].where(df['YEAR BUILT'] >= 1600)          # e.g. 0 or 35
    df['ZIP CODE'] = df['ZIP CODE'].where(df['ZIP CODE'] > 0)
    df['LAND SQUARE FEET'] = df['LAND SQUARE FEET'].where(df['LAND SQUARE FEET'] > 0)
    df['GROSS SQUARE FEET'] = df['GROSS SQUARE FEET'].where(df['GROSS SQUARE FEET'] > 0)

    # Building class category "01 ONE FAMILY DWELLINGS" -> code + name
    cat = df['BUILDING CLASS CATEGORY'].str.extract(r'^(\d{2})\s+(.*)$')
    df['category_code'] = cat[0]
    df['category_name'] = cat[1].str.strip()
    return df


def tax_lot_rows(df, lot_key=('BOROUGH', 'BLOCK', 'LOT')):
    """One row per lot. If a lot appears in several sales, its descriptive values
    come from the most recent sale."""
    lot_key = list(lot_key)
    return (df.sort_values('SALE DATE', kind='stable')
              .groupby(lot_key, as_index=False).tail(1)
              .sort_values(lot_key).reset_index(drop=True))


def tax_lot_columns(lots):
    """The tax_lot columns (without tax_lot_id / neighborhood_id)."""
    return pd.DataFrame({
        'borough_id': lots['BOROUGH'],
        'block': lots['BLOCK'],
        'lot': lots['LOT'],
        'street_address': lots['STREET ADDRESS'],
        'zip_code': lots['ZIP CODE'].astype('Int64').astype('string').str.zfill(5),
        'year_built': lots['YEAR BUILT'].astype('Int64'),
        'land_square_feet': lots['LAND SQUARE FEET'].astype('Int64'),
        'gross_square_feet': lots['GROSS SQUARE FEET'].astype('Int64'),
        'residential_units': pd.to_numeric(lots['RESIDENTIAL UNITS'], errors='coerce').astype('Int64'),
        'commercial_units': pd.to_numeric(lots['COMMERCIAL UNITS'], errors='coerce').astype('Int64'),
        'tax_subclass_code_present': lots['TAX CLASS AT PRESENT'],
        'building_class_code_present': lots['BUILDING CLASS AT PRESENT']})


def refresh_dashboard_views(cursor):
    """Refresh the dashboard materialized views if they exist (created by performance_access.sql)."""
    cursor.execute("SELECT matviewname FROM pg_matviews WHERE schemaname = 'public' ORDER BY 1;")
    names = [r[0] for r in cursor.fetchall()]
    for name in names:
        cursor.execute(f'REFRESH MATERIALIZED VIEW {name};')
    return names
