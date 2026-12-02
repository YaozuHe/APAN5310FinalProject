-- =====================================================================
-- APAN 5310 - Group 7 - Project Checkpoint 5
-- Dream Homes NYC - Performance and access control
-- Run after dream_homes_schema.sql, the ETL load, and cp5_analyst_queries.sql
-- =====================================================================


-- =====================================================================
-- 1. PERFORMANCE
-- =====================================================================

-- 1.1 Materialized views for the executive dashboard.
--     The dashboard reads small pre-computed tables instead of re-running the
--     joins and window functions over 82,803 sales on every page load.
--     (Module 5: use materialized views, not triggers, for summary data.)
CREATE MATERIALIZED VIEW dashboard_monthly AS
SELECT sale_month,
       borough_name,
       property_type,
       COUNT(*)                AS sales,
       SUM(unit_price)         AS total_value,
       ROUND(AVG(unit_price))  AS avg_price
FROM market_sale_typed
WHERE property_type <> 'Other'
GROUP BY sale_month, borough_name, property_type;

CREATE MATERIALIZED VIEW dashboard_agent AS
SELECT * FROM agent_performance;

CREATE MATERIALIZED VIEW dashboard_neighborhood AS
SELECT neighborhood_name,
       borough_name,
       COUNT(*)                AS sales,
       SUM(unit_price)         AS total_value,
       ROUND(AVG(unit_price))  AS avg_price
FROM market_sale_typed
WHERE property_type <> 'Other'
GROUP BY neighborhood_name, borough_name;

CREATE INDEX dashboard_monthly_index ON dashboard_monthly (sale_month, borough_name);

-- Refresh after each monthly ETL load (DOF publishes a new rolling file every month):
-- REFRESH MATERIALIZED VIEW dashboard_monthly;
-- REFRESH MATERIALIZED VIEW dashboard_agent;
-- REFRESH MATERIALIZED VIEW dashboard_neighborhood;

-- 1.2 Indexes. The schema already indexes the main join and filter columns:
--     sale(tax_lot_id), sale(sale_date), sale(agent_id), tax_lot(neighborhood_id).
--     One more for the price filter used by market_sale (sale_price >= 10000):
CREATE INDEX sale_price_index ON sale (sale_price);


-- =====================================================================
-- 2. ACCESS CONTROL (Module 4: roles and GRANT)
-- =====================================================================

-- Analysts: read everything, change nothing
CREATE ROLE analyst;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO analyst;

-- Executives / dashboard: read only the dashboard summaries
CREATE ROLE executive;
GRANT SELECT ON dashboard_monthly, dashboard_agent, dashboard_neighborhood TO executive;

-- ETL account: loads data, cannot drop tables
CREATE ROLE etl_loader;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO etl_loader;

-- Example logins
-- CREATE USER jiayu_analyst  WITH PASSWORD '...' IN ROLE analyst;
-- CREATE USER dashboard_app  WITH PASSWORD '...' IN ROLE executive;


-- =====================================================================
-- 3. REDUNDANCY (run outside SQL)
-- =====================================================================
-- Backups:   pg_dump -Fc dream_homes > dream_homes_YYYYMMDD.dump   (nightly, keep 30 days)
-- Restore:   pg_restore -d dream_homes dream_homes_YYYYMMDD.dump
-- Replica:   a read-only streaming replica serves analysts and the dashboard,
--            so heavy queries never slow down the primary that receives ETL loads.
-- Rebuild:   dream_homes_etl.py can rebuild the whole database from the DOF source files.
