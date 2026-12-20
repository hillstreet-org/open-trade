-- Dependencies of the imported Open Trade dump. No provider schemas or data
-- are imported and the API is the only application-facing database client.
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE SCHEMA auth;
CREATE FUNCTION auth.jwt() RETURNS jsonb
    LANGUAGE sql STABLE
    SET search_path = pg_catalog
    AS $$
        SELECT COALESCE(NULLIF(current_setting('request.jwt.claims', true), ''), '{}')::jsonb;
    $$;
CREATE EXTENSION pgcrypto WITH SCHEMA public;
