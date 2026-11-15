-- Add config summaries and per-step LLM token totals to existing databases.
\getenv app_user APP_USER

BEGIN;

ALTER TABLE processing_runs
    ADD COLUMN IF NOT EXISTS app_config JSONB NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE processing_run_steps
    ADD COLUMN IF NOT EXISTS token_usage JSONB NOT NULL DEFAULT
        '{"promptTokens": 0, "completionTokens": 0, "totalTokens": 0, "calls": 0, "reportedCalls": 0}'::jsonb;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_processing_run_app_config'
          AND conrelid = 'processing_runs'::regclass
    ) THEN
        ALTER TABLE processing_runs
            ADD CONSTRAINT chk_processing_run_app_config
            CHECK (jsonb_typeof(app_config) = 'object');
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_processing_run_step_token_usage'
          AND conrelid = 'processing_run_steps'::regclass
    ) THEN
        ALTER TABLE processing_run_steps
            ADD CONSTRAINT chk_processing_run_step_token_usage
            CHECK (jsonb_typeof(token_usage) = 'object');
    END IF;
END $$;

GRANT SELECT, INSERT, UPDATE ON processing_runs, processing_run_steps
    TO :"app_user";

COMMIT;
