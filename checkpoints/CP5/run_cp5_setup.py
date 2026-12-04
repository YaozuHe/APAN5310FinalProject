# =====================================================================
# Dream Homes NYC - one-click setup for Checkpoint 5
#
# Does everything in order:
#   1. creates the dream_homes database if it does not exist
#   2. runs the ETL (CP4/dream_homes_etl.py) to load all 82,803 sales
#   3. runs the two CP5 SQL files (analyst views, materialized views, roles)
#   4. builds the Metabase dashboard and analyst query library
#
# Folder layout it expects (already set up in "FInal Assignment"):
#   CP4/dream_homes_etl.py, CP4/dream_homes_schema.sql, CP4/data/rollingsales_*.xlsx
#   CP5/cp5_analyst_queries.sql, CP5/cp5_performance_access.sql, CP5/build_metabase_dashboard.py
# =====================================================================

import getpass
import os
import re
import subprocess
import sys
from urllib.parse import quote_plus

CP5 = os.path.dirname(os.path.abspath(__file__))
CP4 = os.path.join(os.path.dirname(CP5), 'CP4')


def step(text):
    print('\n' + '=' * 60 + f'\n{text}\n' + '=' * 60)


# ---------------- 0. packages and passwords ----------------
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

print('\nPlease type the passwords below (they are not shown on screen).')
pg_user = input('PostgreSQL user name [postgres]: ').strip() or 'postgres'
pg_password = getpass.getpass('PostgreSQL password: ')
mb_email = input('Metabase login email: ').strip()
mb_password = getpass.getpass('Metabase password: ')
in_docker = (input('Is Metabase running in Docker? [Y/n]: ').strip().lower() or 'y') != 'n'


def connect(dbname):
    return psycopg2.connect(host='localhost', port=5432, dbname=dbname, user=pg_user, password=pg_password)


# ---------------- 1. database ----------------
step('1. Creating database dream_homes (if needed)')
conn = connect('postgres')
conn.autocommit = True
cur = conn.cursor()
cur.execute("SELECT 1 FROM pg_database WHERE datname = 'dream_homes';")
if cur.fetchone():
    print('dream_homes already exists')
else:
    cur.execute('CREATE DATABASE dream_homes;')
    print('dream_homes created')
conn.close()


# ---------------- 2. ETL ----------------
step('2. Running the ETL (about 1 minute)')
data_files = [f for f in os.listdir(os.path.join(CP4, 'data')) if 'rollingsales_' in f]
print('Source files:', ', '.join(sorted(data_files)))
with open(os.path.join(CP4, 'dream_homes_etl.py')) as f:
    etl_code = f.read()
# Use this computer's PostgreSQL login instead of the one written in the script
etl_code = re.sub(r"conn_url = '.*?'",
                  f"conn_url = 'postgresql+psycopg2://{quote_plus(pg_user)}:{quote_plus(pg_password)}@localhost/dream_homes'",
                  etl_code, count=1)
os.chdir(CP4)
exec(compile(etl_code, 'dream_homes_etl.py', 'exec'), {'__name__': '__main__'})


# ---------------- 3. CP5 SQL files ----------------
step('3. Creating analyst views, materialized views and roles')
conn = connect('dream_homes')
cur = conn.cursor()
for name in ('cp5_analyst_queries.sql', 'cp5_performance_access.sql'):
    with open(os.path.join(CP5, name)) as f:
        sql = f.read()
    if name == 'cp5_analyst_queries.sql':
        sql = sql.split('2. QUERY LIBRARY')[0]          # only the views; the queries are run in Metabase
    # Roles survive a database rebuild, so only create them if they are missing
    sql = re.sub(r'CREATE ROLE (\w+);',
                 r"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '\1') "
                 r"THEN CREATE ROLE \1; END IF; END $$;", sql)
    cur.execute(sql)
    print(name, 'done')
conn.commit()
cur.execute('SELECT COUNT(*) FROM dashboard_monthly;')
print('dashboard_monthly rows:', cur.fetchone()[0])
conn.close()


# ---------------- 4. Metabase ----------------
step('4. Building the Metabase dashboard')
env = dict(os.environ, MB_EMAIL=mb_email, MB_PASSWORD=mb_password,
           PG_USER=pg_user, PG_PASSWORD=pg_password,
           MB_DB_HOST='host.docker.internal' if in_docker else 'localhost')
result = subprocess.run([sys.executable, os.path.join(CP5, 'build_metabase_dashboard.py')], env=env)

if result.returncode == 0:
    step('All done! Open the dashboard link printed above.')
else:
    step('Metabase step failed - copy the error message above and send it to Claude.')
