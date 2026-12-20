-- One-time local/CI database setup. Run as a PostgreSQL superuser:
--   psql -U postgres -h localhost -v ON_ERROR_STOP=1 -f infra/local/setup_local_db.sql
--
-- Creates two roles:
--   supportai_owner  owns the schema and runs migrations
--   supportai_app    used by the API and worker; not the owner, so row-level security applies
-- and two databases: supportai_v2 (development) and supportai_v2_test (automated tests).
-- Passwords come from SUPPORTAI_OWNER_PASSWORD and SUPPORTAI_APP_PASSWORD when set (production);
-- otherwise the local development defaults below are used.

\getenv owner_pw SUPPORTAI_OWNER_PASSWORD
\if :{?owner_pw}
\else
  \set owner_pw supportai_owner_local
\endif
\getenv app_pw SUPPORTAI_APP_PASSWORD
\if :{?app_pw}
\else
  \set app_pw supportai_app_local
\endif

SELECT format('CREATE ROLE supportai_owner LOGIN PASSWORD %L', :'owner_pw')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'supportai_owner')\gexec

SELECT format('CREATE ROLE supportai_app LOGIN PASSWORD %L', :'app_pw')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'supportai_app')\gexec

SELECT 'CREATE DATABASE supportai_v2 OWNER supportai_owner'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'supportai_v2')\gexec

SELECT 'CREATE DATABASE supportai_v2_test OWNER supportai_owner'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'supportai_v2_test')\gexec

\connect supportai_v2
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO supportai_owner;
GRANT USAGE ON SCHEMA public TO supportai_app;
-- pgvector is not a trusted extension, so a superuser creates it (used for knowledge-base search).
CREATE EXTENSION IF NOT EXISTS vector;

\connect supportai_v2_test
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO supportai_owner;
GRANT USAGE ON SCHEMA public TO supportai_app;
CREATE EXTENSION IF NOT EXISTS vector;
