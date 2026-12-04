# =====================================================================
# APAN 5310 - Group 7 - Final Project
# Dream Homes NYC - one-click setup (Windows: run_setup.bat, Mac: python run_setup.py)
#
# Does everything in order:
#   1. asks for the PostgreSQL / Metabase logins and saves the database login to
#      db_config.json (so monthly updates can run on their own later)
#   2. creates the dream_homes database if it does not exist
#   3. runs the full ETL (dream_homes_etl.py): all sales in data/
#   4. runs analyst_queries.sql (views + borough_report function) and
#      performance_access.sql (materialized views, index, roles)
#   5. builds the Metabase dashboard and the analyst query library
# =====================================================================

import getpass
import json
import os
import re
import runpy
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def step(text):
    print('\n' + '=' * 60 + f'\n{text}\n' + '=' * 60)


# ---------------- 0. packages and logins ----------------
step('0. Checking Python packages')
needed = {'pandas': 'pandas', 'sqlalchemy': 'sqlalchemy', 'psycopg2': 'psycopg2-binary',
          'openpyxl': 'openpyxl', 'requests': 'requests'}
missing = []
for module, package in needed.items():
    try:
        __import__(module)
    except ImportError:
        missing.append(package)
if missing:
    print('Installing:', ', '.join(missing))
    subprocess.check_call([sys.executable, '-m', 'pip', 'install', *missing])
print('Packages OK')

import psycopg2  # noqa: E402  (installed above if missing)

print('\nPlease type the logins below (passwords are not shown on screen).')
pg_user = input('PostgreSQL user name [postgres]: ').strip() or 'postgres'
pg_password = getpass.getpass('PostgreSQL password: ')
skip_metabase = input('Build the Metabase dashboard too? [Y/n]: ').strip().lower() == 'n'
if not skip_metabase:
    mb_email = input('Metabase login email: ').strip()
    mb_password = getpass.getpass('Metabase password: ')
    in_docker = (input('Is Metabase running in Docker? [Y/n]: ').strip().lower() or 'y') != 'n'

# Saved next to the scripts so dream_homes_update.py can log in without asking.
# Keep this file private (do not upload it to GitHub).
with open(os.path.join(HERE, 'db_config.json'), 'w', encoding='utf-8') as f:
    json.dump({'user': pg_user, 'password': pg_password, 'host': 'localhost',
               'port': 5432, 'dbname': 'dream_homes'}, f, indent=2)


def connect(dbname):
    return psycopg2.connect(host='localhost', port=5432, dbname=dbname, user=pg_user, password=pg_password)


# ---------------- 1. database ----------------
step('1. Creating database dream_homes (if needed)')
conn = connect('postgres')
conn.autocommit = True
cur = conn.cursor()
cur.execute("SELECT 1 FROM pg_database WHERE datname = 'dream_homes';")
if cur.fetchone():
    print('dream_homes already exists (it will be rebuilt from the files in data/)')
else:
    cur.execute('CREATE DATABASE dream_homes;')
    print('dream_homes created')
conn.close()


# ---------------- 2. full ETL ----------------
step('2. Running the full ETL (about 1 minute)')
os.chdir(HERE)
sys.path.insert(0, HERE)
runpy.run_path(os.path.join(HERE, 'dream_homes_etl.py'), run_name='__main__')


# ---------------- 3. analyst views and performance layer ----------------
step('3. Creating analyst views, materialized views and roles')
conn = connect('dream_homes')
cur = conn.cursor()
for name in ('analyst_queries.sql', 'performance_access.sql'):
    with open(os.path.join(HERE, name), encoding='utf-8') as f:
        sql = f.read()
    if name == 'analyst_queries.sql':
        sql = sql.split('2. QUERY LIBRARY')[0]          # views + function; the queries run in Metabase
    # Roles live outside the database and survive a rebuild, so only create missing ones
    sql = re.sub(r'CREATE ROLE (\w+);',
                 r"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '\1') "
                 r"THEN CREATE ROLE \1; END IF; END $$;", sql)
    cur.execute(sql)
    print(name, 'done')
conn.commit()
cur.execute('SELECT SUM(sales), MAX(sale_month) FROM dashboard_monthly;')
homes, last_month = cur.fetchone()
print(f'dashboard_monthly: {homes:,} residential sales, latest month {last_month}')
conn.close()


# ---------------- 4. Metabase ----------------
if skip_metabase:
    step('All done (Metabase skipped).')
    sys.exit(0)

step('4. Building the Metabase dashboard')
env = dict(os.environ, MB_EMAIL=mb_email, MB_PASSWORD=mb_password,
           PG_USER=pg_user, PG_PASSWORD=pg_password,
           MB_DB_HOST='host.docker.internal' if in_docker else 'localhost')
result = subprocess.run([sys.executable, os.path.join(HERE, 'build_metabase_dashboard.py')], env=env)

if result.returncode == 0:
    step('All done! Open the dashboard link printed above.')
else:
    step('Metabase step failed - copy the error message above and send it to Claude.')
