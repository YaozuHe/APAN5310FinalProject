# =====================================================================
# APAN 5310 - Group 7 - Project Checkpoint 5
# Dream Homes NYC - build the Metabase dashboard and analyst query library
#
# What it creates in Metabase (through the Metabase REST API):
#   1. a connection to the dream_homes PostgreSQL database
#   2. collection "Dream Homes NYC"
#        - "Executive Dashboard": KPI tiles, trend, borough comparison,
#          top neighborhoods, agent leaderboard, with Borough and Property type filters
#        - sub-collection "Analyst Query Library": every query in cp5_analyst_queries.sql
#
# Before running:
#   - dream_homes is loaded (dream_homes_etl.py) and both CP5 SQL files have been run
#   - Metabase is running (java -jar metabase.jar) and you created the admin account
#     at http://localhost:3000
#   - pip install requests
#   - put cp5_analyst_queries.sql in the same folder as this script
# Then: python build_metabase_dashboard.py
# =====================================================================

import os
import re
import sys
import uuid

import requests

# ---------------- settings: change these (or let run_cp5_setup.py fill them in) ----------------
METABASE_URL = os.environ.get('MB_URL', 'http://localhost:3000')
METABASE_EMAIL = os.environ.get('MB_EMAIL', 'you@example.com')   # the admin account you created in Metabase
METABASE_PASSWORD = os.environ.get('MB_PASSWORD', 'your-metabase-password')

# Host as Metabase sees it: 'localhost' for the .jar, 'host.docker.internal' if Metabase runs in Docker
DB = {'host': os.environ.get('MB_DB_HOST', 'host.docker.internal'), 'port': 5432, 'dbname': 'dream_homes',
      'user': os.environ.get('PG_USER', 'postgres'), 'password': os.environ.get('PG_PASSWORD', 'pwd4APAN5310')}

BOROUGHS = ['Manhattan', 'Brooklyn', 'Queens', 'Bronx', 'Staten Island']
PROPERTY_TYPES = ['1-3 Family Home', 'Condo', 'Co-op']
BOROUGH_COLORS = {'Manhattan': '#257de0', 'Brooklyn': '#f47230', 'Queens': '#00b894',
                  'Bronx': '#f2a600', 'Staten Island': '#ee7fac'}


# ---------------- small API helper ----------------
s = requests.Session()


def api(method, path, **kw):
    r = s.request(method, METABASE_URL + path, **kw)
    if r.status_code >= 400:
        print(f'\n{method} {path} failed ({r.status_code}):\n{r.text[:2000]}')
        sys.exit(1)
    return r.json() if r.text else None


login = api('POST', '/api/session', json={'username': METABASE_EMAIL, 'password': METABASE_PASSWORD})
s.headers['X-Metabase-Session'] = str(login['id'])
print('Logged in to Metabase')


# ---------------- 1. database connection ----------------
dbs = api('GET', '/api/database')
dbs = dbs['data'] if isinstance(dbs, dict) else dbs
existing = [d for d in dbs if d['name'] == 'Dream Homes NYC']
if existing:
    db_id = existing[0]['id']
else:
    db_id = api('POST', '/api/database', json={
        'engine': 'postgres', 'name': 'Dream Homes NYC',
        'details': {'host': DB['host'], 'port': DB['port'], 'dbname': DB['dbname'],
                    'user': DB['user'], 'password': DB['password'], 'ssl': False}})['id']
print('Database connection id:', db_id)


# ---------------- 2. collections ----------------
root = api('POST', '/api/collection', json={'name': 'Dream Homes NYC', 'parent_id': None})['id']
analyst = api('POST', '/api/collection', json={'name': 'Analyst Query Library', 'parent_id': root})['id']


def tag(name, label):
    return {'id': str(uuid.uuid4()), 'name': name, 'display-name': label, 'type': 'text'}


def card(name, sql, display, viz=None, tags=None, collection=root, description=None):
    body = {'name': name, 'display': display, 'collection_id': collection,
            'description': description,
            'visualization_settings': viz or {},
            'dataset_query': {'type': 'native', 'database': db_id,
                              'native': {'query': sql, 'template-tags': tags or {}}}}
    c = api('POST', '/api/card', json=body)
    print('  card:', name)
    return c['id'], (tags or {})


# Optional filters: Metabase removes a [[ ... ]] block when its filter is empty
FILTERS = """
WHERE 1 = 1
  [[AND borough_name = {{borough}}]]
  [[AND property_type = {{property_type}}]]"""
BOTH = lambda: {'borough': tag('borough', 'Borough'), 'property_type': tag('property_type', 'Property type')}


# ---------------- 3. executive dashboard cards ----------------
print('Creating dashboard cards')
cards = {}

cards['value'] = card('Total sales value', f"""
SELECT SUM(total_value) AS total_sales_value
FROM dashboard_monthly {FILTERS};""", 'scalar',
    {'column_settings': {'["name","total_sales_value"]': {'prefix': '$', 'scale': 1e-9, 'suffix': 'B',
                                                           'decimals': 2}}}, BOTH())

cards['sales'] = card('Homes sold', f"""
SELECT SUM(sales) AS homes_sold
FROM dashboard_monthly {FILTERS};""", 'scalar', {}, BOTH())

cards['avg'] = card('Average price', f"""
SELECT ROUND(SUM(total_value) / SUM(sales)) AS average_price
FROM dashboard_monthly {FILTERS};""", 'scalar',
    {'column_settings': {'["name","average_price"]': {'prefix': '$', 'scale': 1e-6, 'suffix': 'M',
                                                       'decimals': 2}}}, BOTH())

cards['trend'] = card('Monthly sales value by borough ($M)', f"""
SELECT sale_month,
       borough_name,
       ROUND(SUM(total_value) / 1000000, 1) AS sales_value_m
FROM dashboard_monthly {FILTERS}
GROUP BY sale_month, borough_name
ORDER BY sale_month;""", 'line',
    {'graph.dimensions': ['sale_month', 'borough_name'], 'graph.metrics': ['sales_value_m'],
     'graph.x_axis.title_text': 'Month', 'graph.y_axis.title_text': '$ millions',
     'series_settings': {b: {'color': c} for b, c in BOROUGH_COLORS.items()}}, BOTH())

cards['borough'] = card('Average price by borough', f"""
SELECT borough_name,
       ROUND(SUM(total_value) / SUM(sales)) AS average_price
FROM dashboard_monthly {FILTERS}
GROUP BY borough_name
ORDER BY average_price DESC;""", 'row',
    {'graph.dimensions': ['borough_name'], 'graph.metrics': ['average_price'],
     'graph.show_values': True}, BOTH())

cards['type'] = card('Homes sold by property type', f"""
SELECT property_type,
       SUM(sales) AS homes_sold
FROM dashboard_monthly {FILTERS}
GROUP BY property_type
ORDER BY homes_sold DESC;""", 'bar',
    {'graph.dimensions': ['property_type'], 'graph.metrics': ['homes_sold'],
     'graph.show_values': True}, BOTH())

cards['hoods'] = card('Top 10 neighborhoods by sales value ($M)', """
SELECT neighborhood_name || ' (' || borough_name || ')' AS neighborhood,
       ROUND(total_value / 1000000) AS sales_value_m
FROM dashboard_neighborhood
WHERE 1 = 1
  [[AND borough_name = {{borough}}]]
ORDER BY total_value DESC
LIMIT 10;""", 'row',
    {'graph.dimensions': ['neighborhood'], 'graph.metrics': ['sales_value_m'], 'graph.show_values': True},
    {'borough': tag('borough', 'Borough')})

cards['agents'] = card('Agent leaderboard (all boroughs, full year)', """
SELECT value_rank AS rank,
       agent_name AS agent,
       sales,
       ROUND(total_value / 1000000) AS sales_value_m
FROM dashboard_agent
ORDER BY value_rank;""", 'table')


# ---------------- 4. dashboard with filters ----------------
print('Creating dashboard')
params = [
    {'id': 'borough', 'name': 'Borough', 'slug': 'borough', 'type': 'string/=', 'sectionId': 'string',
     'values_source_type': 'static-list', 'values_source_config': {'values': BOROUGHS}},
    {'id': 'property_type', 'name': 'Property type', 'slug': 'property_type', 'type': 'string/=',
     'sectionId': 'string', 'values_source_type': 'static-list',
     'values_source_config': {'values': PROPERTY_TYPES}},
]
dash = api('POST', '/api/dashboard', json={
    'name': 'Executive Dashboard', 'collection_id': root,
    'description': 'Residential market sales (>= $10,000) recorded by NYC DOF, Nov 2025 - Oct 2026. '
                   'Portfolio deals are counted once. Agents are synthetic.',
    'parameters': params})

# Layout on Metabase's 24-column grid: (card, row, col, width, height)
layout = [('value', 0, 0, 8, 3), ('sales', 0, 8, 8, 3), ('avg', 0, 16, 8, 3),
          ('trend', 3, 0, 16, 7), ('borough', 3, 16, 8, 7),
          ('hoods', 10, 0, 12, 8), ('agents', 10, 12, 12, 8),
          ('type', 18, 0, 12, 6)]

dashcards = []
for i, (key, row, col, w, h) in enumerate(layout):
    card_id, tags = cards[key]
    mappings = [{'parameter_id': name, 'card_id': card_id,
                 'target': ['variable', ['template-tag', name]]} for name in tags]
    dashcards.append({'id': -(i + 1), 'card_id': card_id, 'row': row, 'col': col,
                      'size_x': w, 'size_y': h, 'parameter_mappings': mappings,
                      'visualization_settings': {}})

api('PUT', f"/api/dashboard/{dash['id']}", json={'dashcards': dashcards, 'parameters': params})
print('Dashboard ready:', f"{METABASE_URL}/dashboard/{dash['id']}")


# ---------------- 5. analyst query library ----------------
print('Saving analyst queries')
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cp5_analyst_queries.sql')) as f:
    library = f.read().split('2. QUERY LIBRARY')[1]

# Each query starts with a "-- Qn. title" comment and ends with a semicolon
for title, sql in re.findall(r'-- (Q\d+\.[^\n]*)\n(.*?;)', library, flags=re.S):
    card(title, sql.strip(), 'table', collection=analyst)

print(f'\nDone. Open {METABASE_URL}/collection/{root}')
