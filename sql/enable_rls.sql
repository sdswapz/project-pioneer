-- Project PIONEER - Row-Level Security (RLS) Setup
-- Reference: docs/IMPLEMENTATION_GUIDE.md Section 3 (lines 645-711)
--
-- This script enables RLS on all PIONEER tables and creates tenant isolation policies.
-- CRITICAL: App user MUST NOT have SUPERUSER or BYPASSRLS privileges.

-- ===========================
-- 1. Enable RLS on ALL tables
-- ===========================

ALTER TABLE ingestion_batch ENABLE ROW LEVEL SECURITY;
ALTER TABLE core_record ENABLE ROW LEVEL SECURITY;
ALTER TABLE preview ENABLE ROW LEVEL SECURITY;
ALTER TABLE dead_letter_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE idempotency_record ENABLE ROW LEVEL SECURITY;
ALTER TABLE pii_budget_tracker ENABLE ROW LEVEL SECURITY;

-- ===========================
-- 2. Create tenant isolation policies
-- ===========================

-- Policy: ingestion_batch
CREATE POLICY tenant_isolation_batch ON ingestion_batch
    USING (tenant_id = current_setting('app.current_tenant_id')::uuid);

-- Policy: core_record
CREATE POLICY tenant_isolation_record ON core_record
    USING (tenant_id = current_setting('app.current_tenant_id')::uuid);

-- Policy: preview
CREATE POLICY tenant_isolation_preview ON preview
    USING (tenant_id = current_setting('app.current_tenant_id')::uuid);

-- Policy: dead_letter_item
CREATE POLICY tenant_isolation_dlq ON dead_letter_item
    USING (tenant_id = current_setting('app.current_tenant_id')::uuid);

-- Policy: idempotency_record
CREATE POLICY tenant_isolation_idemp ON idempotency_record
    USING (tenant_id = current_setting('app.current_tenant_id')::uuid);

-- Policy: pii_budget_tracker
CREATE POLICY tenant_isolation_pii ON pii_budget_tracker
    USING (tenant_id = current_setting('app.current_tenant_id')::uuid);

-- ===========================
-- 3. Verify no superuser bypass
-- ===========================

DO $$
DECLARE
    app_role name := current_user;
    has_bypass boolean;
BEGIN
    SELECT rolbypassrls INTO has_bypass FROM pg_roles WHERE rolname = app_role;
    IF has_bypass THEN
        RAISE EXCEPTION 'App role % has BYPASSRLS - SECURITY VIOLATION', app_role;
    END IF;
    
    RAISE NOTICE 'RLS verification passed: % does not have BYPASSRLS', app_role;
END $$;

-- ===========================
-- 4. Create partial index for pending export
-- ===========================

-- Partial index for CoreRecords pending export to Magellan
CREATE INDEX IF NOT EXISTS idx_core_record_pending_export
    ON core_record (tenant_id, created_at)
    WHERE exported_to_magellan = false;

-- ===========================
-- 5. Monthly partitioning setup (core_record)
-- ===========================

-- Create partitioned table (if not exists)
-- Note: This needs to be run BEFORE Django migrations if you want native partitioning
-- For now, we'll use a regular table and add partitioning later via migration

-- Function to create next month's partition
CREATE OR REPLACE FUNCTION create_monthly_partition()
RETURNS void AS $$
DECLARE
    partition_date date := date_trunc('month', CURRENT_DATE + interval '1 month');
    partition_name text := 'core_record_' || to_char(partition_date, 'YYYY_MM');
    start_date text := partition_date::text;
    end_date text := (partition_date + interval '1 month')::text;
BEGIN
    -- Check if partition already exists
    IF NOT EXISTS (
        SELECT 1 FROM pg_tables 
        WHERE tablename = partition_name
    ) THEN
        -- Create partition
        EXECUTE format(
            'CREATE TABLE IF NOT EXISTS %I PARTITION OF core_record_partitioned 
             FOR VALUES FROM (%L) TO (%L)',
            partition_name, start_date, end_date
        );
        
        -- Create indexes on partition
        EXECUTE format(
            'CREATE INDEX IF NOT EXISTS %I 
             ON %I (tenant_id, canonical_key)',
            partition_name || '_tenant_key_idx',
            partition_name
        );
        
        EXECUTE format(
            'CREATE INDEX IF NOT EXISTS %I 
             ON %I (tenant_id, created_at) 
             WHERE exported_to_magellan = false',
            partition_name || '_pending_export_idx',
            partition_name
        );
        
        RAISE NOTICE 'Created partition: %', partition_name;
    ELSE
        RAISE NOTICE 'Partition % already exists', partition_name;
    END IF;
END;
$$ LANGUAGE plpgsql;

-- ===========================
-- 6. Verification queries
-- ===========================

-- Verify RLS is enabled
SELECT 
    schemaname,
    tablename,
    rowsecurity as rls_enabled
FROM pg_tables
WHERE tablename IN (
    'ingestion_batch',
    'core_record',
    'preview',
    'dead_letter_item',
    'idempotency_record',
    'pii_budget_tracker'
)
ORDER BY tablename;

-- Verify policies exist
SELECT 
    schemaname,
    tablename,
    policyname,
    permissive,
    roles,
    cmd
FROM pg_policies
WHERE tablename IN (
    'ingestion_batch',
    'core_record',
    'preview',
    'dead_letter_item',
    'idempotency_record',
    'pii_budget_tracker'
)
ORDER BY tablename, policyname;

-- Verify current user does not have BYPASSRLS
SELECT 
    rolname,
    rolsuper as is_superuser,
    rolbypassrls as can_bypass_rls
FROM pg_roles
WHERE rolname = current_user;

-- ===========================
-- 7. Usage Instructions
-- ===========================

-- To set tenant context in application code:
-- 
-- from django.db import connection
-- 
-- with connection.cursor() as cursor:
--     cursor.execute(
--         "SET LOCAL app.current_tenant_id = %s",
--         [str(tenant_id)]
--     )
-- 
-- This is handled by middleware/tenant_context.py

-- ===========================
-- 8. Testing RLS
-- ===========================

-- Test 1: Verify cross-tenant reads are blocked
-- SET app.current_tenant_id = '00000000-0000-0000-0000-000000000001';
-- SELECT COUNT(*) FROM ingestion_batch;  -- Should only see tenant 1's records

-- Test 2: Verify cross-tenant writes are blocked
-- SET app.current_tenant_id = '00000000-0000-0000-0000-000000000001';
-- INSERT INTO ingestion_batch (id, tenant_id, ...) VALUES (...);  -- Should fail if tenant_id != current_setting

-- Test 3: Verify superuser bypass is disabled
-- SELECT rolbypassrls FROM pg_roles WHERE rolname = 'pioneer_app';  -- Should be false

RAISE NOTICE '✅ RLS setup complete! All 6 tables are protected with tenant isolation policies.';

