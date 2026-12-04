# =====================================================================
# APAN 5310 - Group 7 - Final Project
# Dream Homes NYC - build the Metabase dashboard and analyst query library
#
# What it creates in Metabase (through the Metabase REST API):
#   1. a connection to the dream_homes PostgreSQL database
#   2. collection "Dream Homes NYC"
#        - "Executive Dashboard": KPI tiles, trend, borough comparison,
#          top neighborhoods, agent leaderboard, with Borough and Property type filters
#        - sub-collection "Dashboard charts": the charts the dashboard is built from
#        - sub-collection "Analyst Query Library": every query (Q1-Q13) in analyst_queries.sql
#
# Safe to re-run: an existing "Dream Homes NYC" collection is moved to the trash first.
# The dashboard reads the database live, so after a monthly update (dream_homes_update.py)
# it shows the new data without running this script again.
#
# Normally started by run_setup.py. To run it alone:
#   - dream_homes is loaded and analyst_queries.sql + performance_access.sql have been run
#   - Metabase is running (Docker) and you created the admin account at http://localhost:3000
#   - set MB_EMAIL / MB_PASSWORD / PG_PASSWORD, or edit the settings below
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
BAR_COLOR = '#509EE3'
TYPE_COLORS = {'1-3 Family Home': '#509EE3', 'Condo': '#88BF4D', 'Co-op': '#EF8C8C'}
BOROUGH_COLORS = {'Manhattan': '#257de0', 'Brooklyn': '#f47230', 'Queens': '#00b894',
                  'Bronx': '#f2a600', 'Staten Island': '#ee7fac'}


# ---------------- small API helper ----------------
s = requests.Session()


def api(method, path, allow_fail=False, **kw):
    r = s.request(method, METABASE_URL + path, **kw)
    if r.status_code >= 400:
        if allow_fail:
            return None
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
    api('POST', f'/api/database/{db_id}/sync_schema', allow_fail=True)   # pick up new tables
print('Database connection id:', db_id)


# ---------------- 2. collections (old copy goes to the trash) ----------------
for c in api('GET', '/api/collection'):
    if c.get('name') == 'Dream Homes NYC' and not c.get('archived') and c.get('location', '/') == '/':
        api('PUT', f"/api/collection/{c['id']}", allow_fail=True, json={'archived': True})
        print('Moved the old Dream Homes NYC collection to the trash')
root = api('POST', '/api/collection', json={'name': 'Dream Homes NYC', 'parent_id': None})['id']
analyst = api('POST', '/api/collection', json={'name': 'Analyst Query Library', 'parent_id': root})['id']
charts = api('POST', '/api/collection', json={'name': 'Dashboard charts', 'parent_id': root})['id']


def tag(name, label, kind='text'):
    return {'id': str(uuid.uuid4()), 'name': name, 'display-name': label, 'type': kind}


def card(name, sql, display, viz=None, tags=None, collection=charts, description=None):
    body = {'name': name, 'display': display, 'collection_id': collection,
            'description': description,
            'visualization_settings': viz or {},
            'dataset_query': {'type': 'native', 'database': db_id,
                              'native': {'query': sql, 'template-tags': tags or {}}}}
    c = api('POST', '/api/card', json=body)
    print('  card:', name)
    return c['id'], (tags or {})


# Optional filters: Metabase removes a [[ ... ]] block when its filter is empty.
# Months are stored as the 1st of the month, so a picked date is rounded down to its month.
FILTER_LINES = """
  [[AND borough_name = {{borough}}]]
  [[AND property_type = {{property_type}}]]
  [[AND sale_month >= date_trunc('month', CAST({{from_month}} AS date))]]
  [[AND sale_month <= date_trunc('month', CAST({{to_month}} AS date))]]"""
FILTERS = '\nWHERE 1 = 1' + FILTER_LINES


def ALL():
    return {'borough': tag('borough', 'Borough'), 'property_type': tag('property_type', 'Property type'),
            'from_month': tag('from_month', 'From month', 'date'),
            'to_month': tag('to_month', 'To month', 'date')}


# ---------------- 3. executive dashboard cards ----------------
print('Creating dashboard cards')
cards = {}
LAG_NOTE = ('DOF records sales with a delay, so the latest month is usually incomplete '
            'and its change vs the previous month looks lower than it will end up.')


def bar_settings(dimension, metric, x_title, y_title, color=BAR_COLOR):
    """Single-colour bar/row chart with readable axis titles."""
    return {'graph.dimensions': [dimension], 'graph.metrics': [metric], 'graph.show_values': True,
            'graph.x_axis.title_text': x_title, 'graph.y_axis.title_text': y_title,
            'series_settings': {metric: {'color': color}}}


# Row 1: totals for the selected period
cards['value'] = card('Total sales value', f"""
SELECT SUM(total_value) AS total_sales_value
FROM dashboard_monthly {FILTERS};""", 'scalar',
    {'column_settings': {'["name","total_sales_value"]': {'prefix': '$', 'scale': 1e-9, 'suffix': 'B',
                                                           'decimals': 2}}}, ALL())

cards['sales'] = card('Homes sold', f"""
SELECT SUM(sales) AS homes_sold
FROM dashboard_monthly {FILTERS};""", 'scalar', {}, ALL())

cards['avg'] = card('Average price', f"""
SELECT ROUND(SUM(total_value) / SUM(sales)) AS average_price
FROM dashboard_monthly {FILTERS};""", 'scalar',
    {'column_settings': {'["name","average_price"]': {'prefix': '$', 'scale': 1e-6, 'suffix': 'M',
                                                       'decimals': 2}}}, ALL())

cards['fresh'] = card('Data through', """
SELECT to_char(MAX(sale_date), 'Mon DD, YYYY') AS last_sale_date
FROM sale;""", 'scalar', description='Latest sale date in the database. Moves forward after each monthly update.')

# Row 2: latest month vs the month before (Metabase "Trend" cards)
cards['value_trend'] = card('Sales value, latest month vs previous', f"""
SELECT sale_month,
       SUM(total_value) AS sales_value
FROM dashboard_monthly {FILTERS}
GROUP BY sale_month
ORDER BY sale_month;""", 'smartscalar',
    {'column_settings': {'["name","sales_value"]': {'prefix': '$', 'scale': 1e-9, 'suffix': 'B',
                                                     'decimals': 2}}}, ALL(), description=LAG_NOTE)

cards['sales_trend'] = card('Homes sold, latest month vs previous', f"""
SELECT sale_month,
       SUM(sales) AS homes_sold
FROM dashboard_monthly {FILTERS}
GROUP BY sale_month
ORDER BY sale_month;""", 'smartscalar', {}, ALL(), description=LAG_NOTE)

cards['avg_trend'] = card('Average price, latest month vs previous', f"""
SELECT sale_month,
       ROUND(SUM(total_value) / SUM(sales)) AS average_price
FROM dashboard_monthly {FILTERS}
GROUP BY sale_month
ORDER BY sale_month;""", 'smartscalar',
    {'column_settings': {'["name","average_price"]': {'prefix': '$', 'scale': 1e-6, 'suffix': 'M',
                                                       'decimals': 2}}}, ALL(), description=LAG_NOTE)

# Charts
cards['trend'] = card('Monthly sales value by borough ($M)', f"""
SELECT sale_month,
       borough_name,
       ROUND(SUM(total_value) / 1000000, 1) AS sales_value_m
FROM dashboard_monthly {FILTERS}
GROUP BY sale_month, borough_name
ORDER BY sale_month;""", 'line',
    {'graph.dimensions': ['sale_month', 'borough_name'], 'graph.metrics': ['sales_value_m'],
     'graph.x_axis.title_text': 'Month', 'graph.y_axis.title_text': 'Sales value ($ millions)',
     'series_settings': {b: {'color': c} for b, c in BOROUGH_COLORS.items()}}, ALL())

cards['borough'] = card('Average price by borough', f"""
SELECT borough_name,
       ROUND(SUM(total_value) / SUM(sales)) AS average_price
FROM dashboard_monthly {FILTERS}
GROUP BY borough_name
ORDER BY average_price DESC;""", 'row',
    bar_settings('borough_name', 'average_price', 'Borough', 'Average price ($)'), ALL())

cards['type'] = card('Homes sold by borough and property type', f"""
SELECT borough_name,
       property_type,
       SUM(sales) AS homes_sold
FROM dashboard_monthly {FILTERS}
GROUP BY borough_name, property_type
ORDER BY borough_name;""", 'bar',
    {'graph.dimensions': ['borough_name', 'property_type'], 'graph.metrics': ['homes_sold'],
     'stackable.stack_type': 'stacked',
     'graph.x_axis.title_text': 'Borough', 'graph.y_axis.title_text': 'Homes sold',
     'series_settings': {t: {'color': c} for t, c in TYPE_COLORS.items()}}, ALL())

cards['agents'] = card('Agent leaderboard', f"""
SELECT RANK() OVER (ORDER BY SUM(total_value) DESC)  AS "Rank",
       agent_name                                    AS "Agent",
       SUM(sales)                                    AS "Homes sold",
       ROUND(SUM(total_value) / 1000000)             AS "Sales value ($M)"
FROM dashboard_agent {FILTERS}
GROUP BY agent_name
ORDER BY 1;""", 'table', {}, ALL(), description='Follows the Borough, Property type and month filters.')

cards['hoods'] = card('Top 10 neighborhoods by sales value ($M) - click one to see its sales', f"""
SELECT initcap(neighborhood_name) || ' (' || borough_name || ')' AS neighborhood,
       ROUND(SUM(total_value) / 1000000)                       AS sales_value_m
FROM dashboard_neighborhood {FILTERS}
GROUP BY neighborhood_name, borough_name
ORDER BY SUM(total_value) DESC
LIMIT 10;""", 'row',
    bar_settings('neighborhood', 'sales_value_m', 'Neighborhood', 'Sales value ($ millions)'), ALL())

detail_tags = ALL()
detail_tags['neighborhood'] = tag('neighborhood', 'Neighborhood')
cards['detail'] = card('Sales in the selected neighborhood (latest 200)', f"""
SELECT sale_date                                              AS "Date",
       initcap(neighborhood_name) || ' (' || borough_name || ')' AS "Neighborhood",
       street_address || COALESCE(', ' || apartment_number, '') AS "Address",
       property_type                                          AS "Type",
       ROUND(unit_price)                                      AS "Price ($)",
       agent_name                                             AS "Agent"
FROM market_sale_typed
WHERE property_type <> 'Other'
  [[AND initcap(neighborhood_name) || ' (' || borough_name || ')' = {{{{neighborhood}}}}]]{FILTER_LINES}
ORDER BY sale_date DESC, unit_price DESC
LIMIT 200;""", 'table', {}, detail_tags,
    description='Click a bar in Top 10 neighborhoods to fill the Neighborhood filter.')

cards['loads'] = card('Data loads', """
SELECT load_id                                   AS "Load",
       load_type                                 AS "Type",
       to_char(loaded_at, 'YYYY-MM-DD HH24:MI')  AS "Loaded at",
       rows_in_files                             AS "Rows in files",
       new_sales                                 AS "New sales added"
FROM data_load
ORDER BY load_id DESC;""", 'table',
    description='One row per ETL run: the first full load, then each monthly update.')


# ---------------- 4. dashboard with filters ----------------
print('Creating dashboard')


def text_param(pid, name, values=None):
    p = {'id': pid, 'name': name, 'slug': pid, 'type': 'string/=', 'sectionId': 'string'}
    if values:
        p.update({'values_source_type': 'static-list', 'values_source_config': {'values': values}})
    return p


params = [
    text_param('borough', 'Borough', BOROUGHS),
    text_param('property_type', 'Property type', PROPERTY_TYPES),
    {'id': 'from_month', 'name': 'From month', 'slug': 'from_month', 'type': 'date/single', 'sectionId': 'date'},
    {'id': 'to_month', 'name': 'To month', 'slug': 'to_month', 'type': 'date/single', 'sectionId': 'date'},
    text_param('neighborhood', 'Neighborhood'),
]
dash = api('POST', '/api/dashboard', json={
    'name': 'Executive Dashboard', 'collection_id': root,
    'description': 'Residential market sales (>= $10,000) recorded by NYC DOF in the last 12 months. '
                   'Portfolio deals are counted once. Agents are synthetic.',
    'parameters': params})

# Clicking a neighborhood bar sets the Neighborhood filter (Metabase "crossfilter")
crossfilter = {'click_behavior': {'type': 'crossfilter', 'parameterMapping': {'neighborhood': {
    'id': 'neighborhood',
    'source': {'type': 'column', 'id': 'neighborhood', 'name': 'neighborhood'},
    'target': {'type': 'parameter', 'id': 'neighborhood'}}}}}

# Layout on Metabase's 24-column grid: (card, row, col, width, height)
layout = [('value', 0, 0, 6, 3), ('sales', 0, 6, 6, 3), ('avg', 0, 12, 6, 3), ('fresh', 0, 18, 6, 3),
          ('value_trend', 3, 0, 8, 3), ('sales_trend', 3, 8, 8, 3), ('avg_trend', 3, 16, 8, 3),
          ('trend', 6, 0, 16, 7), ('borough', 6, 16, 8, 7),
          ('type', 13, 0, 14, 7), ('agents', 13, 14, 10, 7),
          ('hoods', 20, 0, 12, 9), ('detail', 20, 12, 12, 9),
          ('loads', 29, 0, 24, 4)]

dashcards = []
for i, (key, row, col, w, h) in enumerate(layout):
    card_id, tags = cards[key]
    mappings = [{'parameter_id': name, 'card_id': card_id,
                 'target': (['dimension', ['template-tag', name]] if tags[name]['type'] == 'dimension'
                            else ['variable', ['template-tag', name]])} for name in tags]
    dashcards.append({'id': -(i + 1), 'card_id': card_id, 'row': row, 'col': col,
                      'size_x': w, 'size_y': h, 'parameter_mappings': mappings,
                      'visualization_settings': crossfilter if key == 'hoods' else {}})

api('PUT', f"/api/dashboard/{dash['id']}", json={'dashcards': dashcards, 'parameters': params})
print('Dashboard ready:', f"{METABASE_URL}/dashboard/{dash['id']}")


# ---------------- 5. analyst query library ----------------
print('Saving analyst queries')
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'analyst_queries.sql'),
          encoding='utf-8') as f:
    library = f.read().split('2. QUERY LIBRARY')[1]

# Each query starts with a "-- Qn. title" comment and ends with a semicolon
for title, sql in re.findall(r'-- (Q\d+\.[^\n]*)\n(.*?;)', library, flags=re.S):
    card(title, sql.strip(), 'table', collection=analyst)

print(f'\nDone. Open {METABASE_URL}/collection/{root}')
