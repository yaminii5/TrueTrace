-- Ensure least-privilege application and migrator roles exist before Alembic 001 runs.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pe_migrator') THEN
        CREATE ROLE pe_migrator WITH LOGIN PASSWORD 'pe_migrator_dev_pw' CREATEDB;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pe_app') THEN
        CREATE ROLE pe_app WITH LOGIN PASSWORD 'pe_app_dev_pw';
    END IF;
END
$$;

ALTER DATABASE productensure OWNER TO pe_migrator;
GRANT ALL PRIVILEGES ON DATABASE productensure TO pe_migrator;
GRANT ALL ON SCHEMA public TO pe_migrator;
