-- Development user and database. Run once, as the database superuser.
-- CREATEDB lets the test runner create its own temporary database.
CREATE ROLE tidebill LOGIN PASSWORD 'dev_tidebill' NOSUPERUSER CREATEDB NOCREATEROLE;
CREATE DATABASE tidebill OWNER tidebill;
