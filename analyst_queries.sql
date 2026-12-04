-- =====================================================================
-- APAN 5310 - Group 7 - Final Project
-- Dream Homes NYC - Analyst layer: shared views + query library (Q1-Q13)
--
-- Analysts query the database directly (pgAdmin or Python/SQLAlchemy).
-- The views below hide the joins across our 12 tables, so analysts can
-- start from one clean table instead of rebuilding joins every time.
-- All queries run on the market_sale view (excludes $0 / nominal transfers)
-- unless noted otherwise.
--
-- Portfolio (bulk) sales: when a whole building is sold in one deal, DOF records
-- every unit with the full deal price (e.g. 65 units each at $77,002,366).
-- 5,927 market sales fall in such deals. We treat rows with the same borough, block,
-- date and price as one deal and spread the price over its units (unit_price);
-- all price measures use unit_price so deals are not counted many times.
-- =====================================================================


-- =====================================================================
-- 1. SHARED VIEWS
-- =====================================================================

-- Simple property type grouping used across reports
CREATE VIEW market_sale_typed AS
SELECT m.*,
       COUNT(*) OVER (PARTITION BY borough_name, block, sale_date, sale_price)              AS units_in_deal,
       ROUND(sale_price / COUNT(*) OVER (PARTITION BY borough_name, block, sale_date, sale_price), 2)
                                                                                           AS unit_price,
       CASE
           WHEN left(building_class_category, 2) IN ('01', '02', '03') THEN '1-3 Family Home'
           WHEN left(building_class_category, 2) IN ('09', '10', '17') THEN 'Co-op'
           WHEN left(building_class_category, 2) IN ('04', '12', '13', '15') THEN 'Condo'
           ELSE 'Other'
       END AS property_type,
       CAST(date_trunc('month', sale_date) AS date) AS sale_month
FROM market_sale m;

-- Monthly sales by borough (feeds the dashboard trend chart)
CREATE VIEW monthly_borough_sales AS
SELECT sale_month,
       borough_name,
       COUNT(*)                 AS sales,
       SUM(unit_price)          AS total_value,
       ROUND(AVG(unit_price))   AS avg_price
FROM market_sale_typed
WHERE property_type <> 'Other'
GROUP BY sale_month, borough_name;

-- Agent performance, ranked overall
CREATE VIEW agent_performance AS
SELECT agent_name,
       COUNT(*)                                    AS sales,
       SUM(unit_price)                             AS total_value,
       ROUND(AVG(unit_price))                      AS avg_price,
       RANK() OVER (ORDER BY SUM(unit_price) DESC) AS value_rank
FROM market_sale_typed
WHERE property_type <> 'Other'
GROUP BY agent_name;


-- Monthly report for one borough, used by Q13 (table function, Module 5 p.9 pattern)
CREATE FUNCTION borough_report (borough varchar(20))
RETURNS TABLE (sale_month date, sales bigint, avg_price numeric, avg_price_3m numeric, running_value_m numeric) AS $$
BEGIN
    RETURN QUERY
    SELECT m.sale_month,
           m.sales,
           m.avg_price,
           ROUND(AVG(m.avg_price) OVER (ORDER BY m.sale_month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)),
           ROUND(SUM(m.total_value) OVER (ORDER BY m.sale_month ROWS UNBOUNDED PRECEDING) / 1000000, 1)
    FROM monthly_borough_sales m
    WHERE m.borough_name = borough_report.borough
    ORDER BY m.sale_month;
END
$$ LANGUAGE plpgsql;


-- =====================================================================
-- 2. QUERY LIBRARY (examples of questions analysts can answer)
-- =====================================================================

-- Q1. Monthly residential sales per borough, with a 3-month moving average price
SELECT sale_month,
       borough_name,
       sales,
       avg_price,
       ROUND(AVG(avg_price) OVER (PARTITION BY borough_name
                                  ORDER BY sale_month
                                  ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)) AS avg_price_3m
FROM monthly_borough_sales
ORDER BY borough_name, sale_month;


-- Q2. Top 10 neighborhoods by total residential sales value
SELECT neighborhood_name,
       borough_name,
       COUNT(*)                                    AS sales,
       SUM(unit_price)                             AS total_value,
       RANK() OVER (ORDER BY SUM(unit_price) DESC) AS value_rank
FROM market_sale_typed
WHERE property_type <> 'Other'
GROUP BY neighborhood_name, borough_name
ORDER BY value_rank
LIMIT 10;


-- Q3. Average price per square foot of 1-3 family homes, by borough
--     (gross square feet is only reported for houses, not apartment units)
SELECT borough_name,
       COUNT(*)                                       AS sales,
       ROUND(AVG(unit_price / gross_square_feet), 0)  AS avg_price_per_sqft
FROM market_sale_typed
WHERE property_type = '1-3 Family Home'
  AND gross_square_feet > 0
GROUP BY borough_name
ORDER BY avg_price_per_sqft DESC;


-- Q4. Best agent in each borough (rank within borough)
SELECT *
FROM (SELECT borough_name,
             agent_name,
             COUNT(*)        AS sales,
             SUM(unit_price) AS total_value,
             RANK() OVER (PARTITION BY borough_name ORDER BY SUM(unit_price) DESC) AS borough_rank
      FROM market_sale_typed
      WHERE property_type <> 'Other'
      GROUP BY borough_name, agent_name) ranked
WHERE borough_rank = 1
ORDER BY borough_name;


-- Q5. Co-op vs. condo: average apartment price by borough
SELECT borough_name,
       ROUND(AVG(CASE WHEN property_type = 'Co-op' THEN unit_price END)) AS avg_coop_price,
       ROUND(AVG(CASE WHEN property_type = 'Condo' THEN unit_price END)) AS avg_condo_price,
       COUNT(CASE WHEN property_type = 'Co-op' THEN 1 END)               AS coop_sales,
       COUNT(CASE WHEN property_type = 'Condo' THEN 1 END)               AS condo_sales
FROM market_sale_typed
GROUP BY borough_name
ORDER BY borough_name;


-- Q6. Homes resold within the year (single-unit sales only):
--     first vs. last price for the same lot and apartment
SELECT *
FROM (SELECT DISTINCT
             borough_name,
             street_address,
             apartment_number,
             FIRST_VALUE(sale_price) OVER w AS first_price,
             LAST_VALUE(sale_price)  OVER w AS last_price,
             COUNT(*)                OVER w AS times_sold
      FROM market_sale_typed
      WHERE property_type <> 'Other'
        AND units_in_deal = 1
      WINDOW w AS (PARTITION BY borough_name, block, lot, apartment_number
                   ORDER BY sale_date
                   RANGE BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)) resales
WHERE times_sold > 1
ORDER BY times_sold DESC, borough_name
LIMIT 20;


-- Q7. Share of recorded transfers that are non-market ($0 or under $10,000), by borough
--     (uses sale_detail, which keeps every recorded sale)
SELECT borough_name,
       COUNT(*)                                          AS all_transfers,
       COUNT(CASE WHEN sale_price < 10000 THEN 1 END)    AS non_market,
       ROUND(100.0 * COUNT(CASE WHEN sale_price < 10000 THEN 1 END) / COUNT(*), 1) AS pct_non_market
FROM sale_detail
GROUP BY borough_name
ORDER BY pct_non_market DESC;


-- Q8. Price by building age (1-3 family homes)
SELECT CASE
           WHEN year_built < 1940 THEN '1. Before 1940'
           WHEN year_built < 1980 THEN '2. 1940-1979'
           WHEN year_built < 2010 THEN '3. 1980-2009'
           ELSE                        '4. 2010 or later'
       END                      AS built,
       COUNT(*)                 AS sales,
       ROUND(AVG(unit_price))   AS avg_price
FROM market_sale_typed
WHERE property_type = '1-3 Family Home'
  AND year_built IS NOT NULL
GROUP BY 1
ORDER BY 1;


-- Q9. Property type mix: each borough's residential sales by type, with its share of the borough
WITH type_sales AS (
    SELECT borough_name,
           property_type,
           COUNT(*)        AS sales,
           SUM(unit_price) AS total_value
    FROM market_sale_typed
    WHERE property_type <> 'Other'
    GROUP BY borough_name, property_type
)
SELECT borough_name,
       property_type,
       sales,
       ROUND(100.0 * sales / SUM(sales) OVER (PARTITION BY borough_name), 1)             AS pct_of_borough_sales,
       ROUND(100.0 * total_value / SUM(total_value) OVER (PARTITION BY borough_name), 1) AS pct_of_borough_value
FROM type_sales
ORDER BY borough_name, sales DESC;


-- Q10. Year-to-date sales value per borough (running total by month)
SELECT sale_month,
       borough_name,
       ROUND(total_value / 1000000, 1)                                AS month_value_m,
       ROUND(SUM(total_value) OVER (PARTITION BY borough_name
                                    ORDER BY sale_month
                                    ROWS UNBOUNDED PRECEDING) / 1000000, 1) AS running_value_m
FROM monthly_borough_sales
ORDER BY borough_name, sale_month;


-- Q11. Price bands: 1-3 family home prices split into quartiles within each borough
SELECT borough_name,
       quartile,
       COUNT(*)                AS sales,
       MIN(unit_price)         AS lowest_price,
       MAX(unit_price)         AS highest_price,
       ROUND(AVG(unit_price))  AS avg_price
FROM (SELECT borough_name,
             unit_price,
             NTILE(4) OVER (PARTITION BY borough_name ORDER BY unit_price) AS quartile
      FROM market_sale_typed
      WHERE property_type = '1-3 Family Home') q
GROUP BY borough_name, quartile
ORDER BY borough_name, quartile;


-- Q12. Neighborhoods that sell above their borough's average price (top 3 per borough, 50+ sales)
WITH hood AS (
    SELECT borough_name,
           neighborhood_name,
           COUNT(*)        AS sales,
           AVG(unit_price) AS avg_price
    FROM market_sale_typed
    WHERE property_type <> 'Other'
    GROUP BY borough_name, neighborhood_name
    HAVING COUNT(*) >= 50
),
borough_avg AS (
    SELECT borough_name,
           AVG(unit_price) AS borough_price
    FROM market_sale_typed
    WHERE property_type <> 'Other'
    GROUP BY borough_name
)
SELECT *
FROM (SELECT h.borough_name,
             h.neighborhood_name,
             h.sales,
             ROUND(h.avg_price)                                    AS avg_price,
             ROUND(100.0 * (h.avg_price / b.borough_price - 1), 1) AS pct_above_borough,
             DENSE_RANK() OVER (PARTITION BY h.borough_name
                                ORDER BY h.avg_price / b.borough_price DESC) AS premium_rank
      FROM hood h
      JOIN borough_avg b ON h.borough_name = b.borough_name) ranked
WHERE premium_rank <= 3
ORDER BY borough_name, premium_rank;


-- Q13. Monthly report for one borough (table function borough_report, change the name to rerun)
SELECT *
FROM borough_report('Brooklyn');
