-- MediCare PostgreSQL 18 Initialization Script
-- Run this locally using pgAdmin 4 Query Tool or psql as the postgres superuser:
--   & "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h 127.0.0.1 -p 5432 -f backend/scripts/init_db.sql
--
-- 1. Create the application database (skip if it already exists).
SELECT 'CREATE DATABASE medicare_db WITH ENCODING ''UTF8'''
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'medicare_db')\gexec

-- 2. Connect to medicare_db and enable pgvector (once pgvector is installed for PostgreSQL 18):
-- \c medicare_db
-- CREATE EXTENSION IF NOT EXISTS vector;
