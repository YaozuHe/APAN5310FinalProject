-- =====================================================================
-- APAN 5310 - Group 7 - Final Project
-- Dream Homes NYC - Database Schema (PostgreSQL)
-- (Checkpoint 3 schema + data_load table for monthly updates)
-- Team: Jiayu Shi, Tianyang Gu, Yaozu He, Shaobo Shi
--
-- Data source: NYC Department of Finance, Rolling Sales files for all
-- five boroughs (sales from Nov 2025 to Oct 2026, 82,803 rows).
-- Every column comes from the source files except agent names,
-- which are made up for this project.
--
-- Functional dependencies (each one verified on all 82,803 rows):
--   * neighborhood -> borough            (SUNNYSIDE and JAMAICA BAY exist in two boroughs,
--                                          so neighborhoods get their own id)
--   * building class -> category         (162 classes, each in exactly one category)
--   * category -> tax class at sale      (01-06 -> 1, 07-17 -> 2, 21-49 -> 4)
--   * tax subclass (1A, 2C, ...) -> tax class
--   * borough + block + lot -> neighborhood, street address, zip code, year built, size,
--     units, present tax subclass and present building class           => tax_lot
--   * tax lot + date -> building class at time of sale   (several co-op units of one lot can sell
--     on the same day; they always carry the same class)               => lot_building_class
--   * apartment, price, date and agent depend on the sale             => sale
--   * load id -> file names, load time, row counts                     => data_load
--     (one row per ETL run; every sale records which load brought it in)
--
-- Attributes not stored:
--   * TAX CLASS AT TIME OF SALE  - determined by the building class category
--   * TOTAL UNITS                - always RESIDENTIAL UNITS + COMMERCIAL UNITS
--   * EASEMENT                   - empty in every row
--   * the unit part of ADDRESS   - co-op sales put the apartment in the address
--     (e.g. "150 WEST 55TH STREET, 5A"); it is split off and stored as apartment_number
--
-- Run this file on a new, empty database.
-- =====================================================================


-- =====================================================================
-- 1. TABLES
-- =====================================================================

-- 1 Manhattan, 2 Bronx, 3 Brooklyn, 4 Queens, 5 Staten Island (DOF borough codes)
CREATE TABLE borough (
    borough_id    smallint,
    borough_name  varchar(20) NOT NULL,
    PRIMARY KEY (borough_id),
    UNIQUE (borough_name),
    CHECK (borough_id BETWEEN 1 AND 5)
);

CREATE TABLE neighborhood (
    neighborhood_id    integer,
    neighborhood_name  varchar(50) NOT NULL,
    borough_id         smallint    NOT NULL,
    PRIMARY KEY (neighborhood_id),
    UNIQUE (neighborhood_name, borough_id),
    UNIQUE (neighborhood_id, borough_id),     -- target of the composite foreign key in tax_lot
    FOREIGN KEY (borough_id) REFERENCES borough (borough_id)
);

-- Main tax classes as defined in the DOF glossary
CREATE TABLE tax_class (
    tax_class_code  char(1),
    description     varchar(300) NOT NULL,
    PRIMARY KEY (tax_class_code),
    CHECK (tax_class_code IN ('1', '2', '3', '4'))
);

-- Tax class codes used in "TAX CLASS AT PRESENT" (1, 1A, 1B, 1C, 1D, 2, 2A, 2B, 2C, 4)
CREATE TABLE tax_subclass (
    tax_subclass_code  varchar(2),
    tax_class_code     char(1) NOT NULL,
    PRIMARY KEY (tax_subclass_code),
    FOREIGN KEY (tax_class_code) REFERENCES tax_class (tax_class_code),
    CHECK (tax_subclass_code LIKE tax_class_code || '%')   -- e.g. '2A' must belong to class '2'
);

-- e.g. '01' ONE FAMILY DWELLINGS (tax class 1), '13' CONDOS - ELEVATOR APARTMENTS (tax class 2)
CREATE TABLE building_class_category (
    category_code   char(2),
    category_name   varchar(60) NOT NULL,
    tax_class_code  char(1)     NOT NULL,
    PRIMARY KEY (category_code),
    UNIQUE (category_name),
    FOREIGN KEY (tax_class_code) REFERENCES tax_class (tax_class_code)
);

-- e.g. A1, C6, R4
CREATE TABLE building_class (
    building_class_code  char(2),
    category_code        char(2) NOT NULL,
    PRIMARY KEY (building_class_code),
    FOREIGN KEY (category_code) REFERENCES building_class_category (category_code)
);

-- One row per tax lot (borough + block + lot). Condo units have their own lot;
-- co-op apartments share the building's lot and are told apart by apartment number on the sale.
CREATE TABLE tax_lot (
    tax_lot_id                   integer,
    borough_id                   smallint     NOT NULL,
    block                        integer      NOT NULL,
    lot                          integer      NOT NULL,
    neighborhood_id              integer      NOT NULL,
    street_address               varchar(100),            -- one source row has no address
    zip_code                     char(5),
    year_built                   smallint,
    land_square_feet             integer,
    gross_square_feet            integer,
    residential_units            integer,
    commercial_units             integer,
    tax_subclass_code_present    varchar(2),
    building_class_code_present  char(2),
    PRIMARY KEY (tax_lot_id),
    UNIQUE (borough_id, block, lot),
    -- composite key: the lot's neighborhood must be in the lot's borough
    FOREIGN KEY (neighborhood_id, borough_id) REFERENCES neighborhood (neighborhood_id, borough_id),
    FOREIGN KEY (tax_subclass_code_present)   REFERENCES tax_subclass (tax_subclass_code),
    FOREIGN KEY (building_class_code_present) REFERENCES building_class (building_class_code),
    CHECK (block > 0 AND lot > 0),
    CHECK (year_built BETWEEN 1600 AND 2100),
    CHECK (land_square_feet >= 0 AND gross_square_feet >= 0),
    CHECK (residential_units >= 0 AND commercial_units >= 0)
);

-- Building class of a lot on a given date ("BUILDING CLASS AT TIME OF SALE").
-- It depends on the lot and the date, not on the individual sale, so it gets its own table.
CREATE TABLE lot_building_class (
    tax_lot_id           integer NOT NULL,
    effective_date       date    NOT NULL,
    building_class_code  char(2) NOT NULL,
    PRIMARY KEY (tax_lot_id, effective_date),
    FOREIGN KEY (tax_lot_id)          REFERENCES tax_lot (tax_lot_id),
    FOREIGN KEY (building_class_code) REFERENCES building_class (building_class_code)
);

-- Made-up agents (the only non-source data in the database)
CREATE TABLE agent (
    agent_id    integer,
    first_name  varchar(50) NOT NULL,
    last_name   varchar(50) NOT NULL,
    PRIMARY KEY (agent_id),
    UNIQUE (first_name, last_name)
);

-- One row per ETL run: the first full load, then one per monthly update
CREATE TABLE data_load (
    load_id        integer,
    load_type      varchar(10)  NOT NULL,
    file_names     varchar(300) NOT NULL,
    loaded_at      timestamp    NOT NULL,
    rows_in_files  integer      NOT NULL,
    new_sales      integer      NOT NULL,
    PRIMARY KEY (load_id),
    CHECK (load_type IN ('full', 'update')),
    CHECK (rows_in_files >= 0 AND new_sales >= 0)
);

-- One row per recorded sale. A $0 sale is a transfer without cash consideration (DOF glossary).
CREATE TABLE sale (
    sale_id           integer,
    tax_lot_id        integer       NOT NULL,
    apartment_number  varchar(20),
    sale_price        numeric(12,2) NOT NULL,
    sale_date         date          NOT NULL,
    agent_id          integer       NOT NULL,
    load_id           integer       NOT NULL,
    PRIMARY KEY (sale_id),
    -- the lot's building class on the sale date must be recorded
    FOREIGN KEY (tax_lot_id, sale_date) REFERENCES lot_building_class (tax_lot_id, effective_date),
    FOREIGN KEY (agent_id)              REFERENCES agent (agent_id),
    FOREIGN KEY (load_id)               REFERENCES data_load (load_id),
    CHECK (sale_price >= 0),
    CHECK (sale_date >= date '2003-01-01')
);

-- Audit trail filled by trigger when a sale price is corrected
CREATE TABLE sale_price_audit (
    audit_id    integer,
    sale_id     integer       NOT NULL,
    old_price   numeric(12,2) NOT NULL,
    new_price   numeric(12,2) NOT NULL,
    changed_at  timestamp     NOT NULL,
    PRIMARY KEY (audit_id),
    FOREIGN KEY (sale_id) REFERENCES sale (sale_id)
        ON DELETE CASCADE
);


-- Indexes on columns used for joins and filters
CREATE INDEX tax_lot_neighborhood_index ON tax_lot (neighborhood_id);
CREATE INDEX sale_tax_lot_index         ON sale (tax_lot_id);
CREATE INDEX sale_date_index            ON sale (sale_date);
CREATE INDEX sale_agent_index           ON sale (agent_id);
CREATE INDEX sale_load_index            ON sale (load_id);


-- =====================================================================
-- 2. TRIGGERS
-- =====================================================================

-- 2.1 Blank apartment number -> NULL (same idea as setnull_trigger in Module 5, p.20)
CREATE FUNCTION set_null_apartment() RETURNS trigger AS $$
BEGIN
    IF NEW.apartment_number = '' OR NEW.apartment_number = ' ' THEN
        NEW.apartment_number := NULL;
    END IF;
    RETURN NEW;
END
$$ LANGUAGE plpgsql;

CREATE TRIGGER setnull_apartment_trigger
BEFORE INSERT OR UPDATE ON sale
FOR EACH ROW
EXECUTE PROCEDURE set_null_apartment();


-- 2.2 Keep a history of sale price corrections
CREATE FUNCTION log_sale_price_change() RETURNS trigger AS $$
DECLARE
    next_id integer;
BEGIN
    SELECT COALESCE(MAX(audit_id), 0) + 1 INTO next_id
    FROM sale_price_audit;

    INSERT INTO sale_price_audit
    VALUES (next_id, OLD.sale_id, OLD.sale_price, NEW.sale_price, CURRENT_TIMESTAMP);
    RETURN NEW;
END
$$ LANGUAGE plpgsql;

CREATE TRIGGER log_sale_price_trigger
AFTER UPDATE OF sale_price ON sale
FOR EACH ROW
WHEN (OLD.sale_price <> NEW.sale_price)
EXECUTE PROCEDURE log_sale_price_change();


-- =====================================================================
-- 3. VIEWS
-- =====================================================================

-- Rebuilds the original file layout (plus agent) for queries and the dashboard
CREATE VIEW sale_detail AS
SELECT s.sale_id,
       b.borough_name,
       n.neighborhood_name,
       c.category_code || ' ' || c.category_name AS building_class_category,
       t.block,
       t.lot,
       t.street_address,
       s.apartment_number,
       t.zip_code,
       t.residential_units,
       t.commercial_units,
       t.residential_units + t.commercial_units AS total_units,
       t.land_square_feet,
       t.gross_square_feet,
       t.year_built,
       c.tax_class_code AS tax_class_at_sale,
       lbc.building_class_code AS building_class_at_sale,
       s.sale_price,
       s.sale_date,
       a.first_name || ' ' || a.last_name AS agent_name
FROM sale s
JOIN tax_lot t                 ON s.tax_lot_id = t.tax_lot_id
JOIN neighborhood n            ON t.neighborhood_id = n.neighborhood_id
JOIN borough b                 ON t.borough_id = b.borough_id
JOIN lot_building_class lbc    ON s.tax_lot_id = lbc.tax_lot_id AND s.sale_date = lbc.effective_date
JOIN building_class bc         ON lbc.building_class_code = bc.building_class_code
JOIN building_class_category c ON bc.category_code = c.category_code
JOIN agent a                   ON s.agent_id = a.agent_id;

-- Market sales only: excludes $0 transfers and nominal prices under $10,000
CREATE VIEW market_sale AS
SELECT *
FROM sale_detail
WHERE sale_price >= 10000;
