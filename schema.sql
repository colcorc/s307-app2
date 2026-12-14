-- Starter schema. This one practice table exists so app.py runs and you
-- can confirm your database connection works end to end.
--
-- Replace this with the tables from your own ERD before you start on
-- your actual project. Keep the same habits: a SERIAL primary key,
-- NOT NULL where a value is required, CHECK constraints for simple
-- business rules, and foreign keys for any relationships between tables.
--
-- WARNING: running this file deletes the items table and every row in it.

DROP TABLE IF EXISTS items CASCADE;

CREATE TABLE items (
    item_id     SERIAL PRIMARY KEY,
    name        VARCHAR(150)  NOT NULL,
    category    VARCHAR(50)   NOT NULL DEFAULT 'General',
    price       NUMERIC(8, 2) NOT NULL DEFAULT 0 CHECK (price >= 0),
    quantity    INTEGER       NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    created_at  TIMESTAMP     NOT NULL DEFAULT NOW()
);
