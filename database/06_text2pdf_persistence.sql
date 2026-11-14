-- Run against existing databases before using database-backed PDF caching.
-- Generated files are write-only exports. PostgreSQL owns PDF bytes and plans.
\getenv app_user APP_USER

BEGIN;

CREATE TABLE IF NOT EXISTS text2pdf_page_plans (
    run_id BIGINT NOT NULL REFERENCES processing_runs (id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number > 0),
    plan JSONB NOT NULL CHECK (jsonb_typeof(plan) = 'object'),
    created_at TIMESTAMPTZ(6) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ(6) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (run_id, page_number)
);

CREATE TABLE IF NOT EXISTS text2pdf_cache (
    cache_key BYTEA PRIMARY KEY CHECK (octet_length(cache_key) = 32),
    run_id BIGINT NOT NULL REFERENCES processing_runs (id) ON DELETE CASCADE,
    settings JSONB NOT NULL CHECK (jsonb_typeof(settings) = 'object'),
    pdf_content BYTEA NOT NULL CHECK (
        substring(pdf_content FROM 1 FOR 5) = decode('255044462d', 'hex')
    ),
    pdf_sha256 BYTEA NOT NULL CHECK (octet_length(pdf_sha256) = 32),
    page_count INTEGER NOT NULL CHECK (page_count > 0),
    created_at TIMESTAMPTZ(6) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ(6) NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_text2pdf_cache_run ON text2pdf_cache (run_id);

GRANT SELECT, INSERT, UPDATE ON text2pdf_page_plans, text2pdf_cache TO :"app_user";

COMMIT;
