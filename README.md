# Dream Homes NYC

APAN 5310 final project, Group 7 (Jiayu Shi, Tianyang Gu, Yaozu He, Shaobo Shi).

We built a PostgreSQL database for a made-up real estate company in New York using the
NYC Department of Finance Rolling Sales data for all five boroughs (Nov 2025 to Oct 2026,
82,803 sales). Agent names are the only thing we made up. On top of the database there is a
Python ETL, 13 analysis queries and a Metabase dashboard.

## Setup

You need PostgreSQL, Python 3 and Docker. Start Metabase with

```
docker run -d -p 3000:3000 --name metabase --restart always metabase/metabase
```

then go to http://localhost:3000, make an admin account and skip the "Add your data" step.

After that, on Windows double-click `run_setup.bat`. On a Mac:

```
python3 -m venv ~/apan5310-venv
source ~/apan5310-venv/bin/activate
python run_setup.py
```

Change the folder and environment name to what you have on your computer. It asks for your PostgreSQL and Metabase logins, creates the `dream_homes` database, loads
everything in `data/`, runs the SQL files and builds the dashboard. Takes about 2 minutes and
can be re-run.

## Monthly updates

DOF posts new files every month. `run_update.bat` (or `python dream_homes_update.py --download`)
downloads them, adds only the sales we don't have yet and refreshes the dashboard views.
`schedule_monthly_update.bat` sets this up to run by itself on the 15th of each month.

If the download doesn't work, put the five `rollingsales_*.xlsx` files into `new_data/` and run
`python dream_homes_update.py`. Adding `--dry-run` shows what would be added without changing
anything.

## Querying from Python

Analysts don't have to use pgAdmin or Metabase. `analyst_python_example.ipynb` connects with
SQLAlchemy, calls `borough_report()`, works on the results in pandas, draws a chart and saves a
CSV. It needs `matplotlib` and Jupyter on top of the setup packages
(`pip install matplotlib notebook`).

## Files

- `dream_homes_schema.sql`: the 12 tables, constraints, triggers and views
- `etl_common.py`: reading and cleaning the DOF files (used by both ETL scripts)
- `dream_homes_etl.py`: full load from scratch, with checks against the source files
- `dream_homes_update.py`: monthly update
- `analyst_queries.sql`: views for analysts, the `borough_report()` function and queries Q1-Q13
- `performance_access.sql`: materialized views for the dashboard, an index and user roles
- `build_metabase_dashboard.py`: creates the dashboard and saves the queries in Metabase
- `analyst_python_example.ipynb`: an analyst querying the database from Python (pandas + a chart)
- `docs/executive_dashboard.pdf`: the Metabase dashboard exported to PDF
- `docs/`: ERD (also on [Lucidchart](https://lucid.app/lucidchart/49318898-bdff-4635-be04-b9d1ac01e10a/edit?invitationId=inv_b6f6c5d2-a1b6-4d29-976b-eb00ed81f97c))
- `data/`: the original DOF files

Setup saves your database login in `db_config.json` so the monthly update can run on its own.
That file is in `.gitignore`.
