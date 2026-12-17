-- One-time local/CI database setup. Run as a PostgreSQL superuser:
--   psql -U postgres -h localhost -v ON_ERROR_STOP=1 -f infra/local/setup_local_db.sql
--
-- Creates two roles:
--   supportai_owner  owns the schema and runs migrations
--   supportai_app    used by the API and worker; not the owner, so row-level security applies
-- and two databases: supportai_v2 (development) and supportai_v2_test (automated tests).
-- The passwords below are for local development only.

SELECT 'CREATE ROLE supportai_owner LOGIN PASSWORD ''supportai_owner_local'''
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'supportai_owner')\gexec

SELECT 'CREATE ROLE supportai_app LOGIN PASSWORD ''supportai_app_local'''
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'supportai_app')\gexec

SELECT 'CREATE DATABASE supportai_v2 OWNER supportai_owner'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'supportai_v2')\gexec

SELECT 'CREATE DATABASE supportai_v2_test OWNER supportai_owner'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'supportai_v2_test')\gexec

\connect supportai_v2
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO supportai_owner;
GRANT USAGE ON SCHEMA public TO supportai_app;
-- pgvector is not a trusted extension, so a superuser creates it (used from milestone M3).
CREATE EXTENSION IF NOT EXISTS vector;

\connect supportai_v2_test
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO supportai_owner;
GRANT USAGE ON SCHEMA public TO supportai_app;
CREATE EXTENSION IF NOT EXISTS vector;
