-- =====================================================================
-- seed.sql: sample rows for the practice items table
--
-- Run this AFTER schema.sql, in the Supabase SQL Editor.
-- It gives the Home and Reports pages something to show before anyone
-- types data in by hand. The data is made up, for illustration only.
--
-- Safe to run more than once: the TRUNCATE line empties the table and
-- resets item_id back to 1 first, so you never get duplicates.
-- That also means it erases any rows you added yourself.
-- =====================================================================

TRUNCATE TABLE items RESTART IDENTITY;

-- We list the columns we are filling in. item_id and created_at are left
-- out on purpose: Postgres fills them in for us (SERIAL and DEFAULT NOW()).
INSERT INTO items (name, category, price, quantity) VALUES
    ('Spiral Notebook, College Ruled',   'School Supplies',  4.49, 120),
    ('Mechanical Pencil Set (0.7mm)',    'School Supplies',  6.75,  80),
    ('Highlighter 5-Pack',               'School Supplies',  5.99,  95),
    ('Scantron Form 882-E, 10-Pack',     'School Supplies',  4.25, 200),
    ('Three-Ring Binder, 1 inch',        'School Supplies',  7.50,  60),
    ('Graphing Calculator',              'Electronics',    129.99,  15),
    ('USB-C Laptop Charger, 65W',        'Electronics',     34.99,  40),
    ('Wireless Mouse',                   'Electronics',     19.99,  55),
    ('Noise-Isolating Earbuds',          'Electronics',     29.99,  35),
    ('64 GB USB Flash Drive',            'Electronics',     12.99,  70),
    ('Crewneck Sweatshirt',              'Apparel',         44.99,  45),
    ('Short-Sleeve T-Shirt',             'Apparel',         19.99,  90),
    ('Baseball Cap',                     'Apparel',         22.50,  50),
    ('Knit Beanie',                      'Apparel',         18.00,  30),
    ('Intro to Data Management',         'Textbooks',      139.95,  25),
    ('Business Statistics, 5th Edition', 'Textbooks',      154.50,  20),
    ('SQL for Beginners',                'Textbooks',       49.99,  40),
    ('Stainless Water Bottle',           'Dorm and Living', 24.99,  65),
    ('Desk Lamp, LED',                   'Dorm and Living', 27.49,  25),
    ('Extension Cord with USB Ports',    'Dorm and Living', 16.99,   0);

-- Check your work: this should return 20.
SELECT COUNT(*) AS rows_loaded FROM items;
