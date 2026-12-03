-- Defence in depth for hosted PostgreSQL (Supabase): enable row level security on every table.
-- No policies are added and RLS is not FORCEd, so the owning role the application and Flyway
-- connect as keeps full access, while any other role (for example Supabase's anon and
-- authenticated Data API roles) sees no rows even if it is granted access by mistake.
--
-- flyway_schema_history is skipped on purpose: while migrating, Flyway holds a lock on it from a
-- second connection, so ALTER TABLE on it here would wait forever. It holds only migration names
-- and checksums, and deploy/supabase-setup.sql already denies other roles the schema.
--
-- Every later migration that creates a table must also enable RLS on it; PostgresSchemaTests
-- fails when an application table in the schema does not.
DO $$
DECLARE
    t record;
BEGIN
    FOR t IN SELECT tablename FROM pg_tables
             WHERE schemaname = current_schema() AND tablename <> 'flyway_schema_history' LOOP
        EXECUTE format('ALTER TABLE %I.%I ENABLE ROW LEVEL SECURITY', current_schema(), t.tablename);
    END LOOP;
END
$$;
