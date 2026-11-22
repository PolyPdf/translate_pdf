-- Store the combined original/translated comparison before exporting it.
\getenv end2end_enabled DEV_MODE
\if :end2end_enabled
\getenv app_user APP_USER

BEGIN;

ALTER TABLE end2end_suites
    ADD COLUMN IF NOT EXISTS comparison_pdf BYTEA,
    ADD COLUMN IF NOT EXISTS comparison_page_count INTEGER;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_end2end_suite_comparison_pdf'
          AND conrelid = 'end2end_suites'::regclass
    ) THEN
        ALTER TABLE end2end_suites
            ADD CONSTRAINT chk_end2end_suite_comparison_pdf CHECK (
                (comparison_pdf IS NULL AND comparison_page_count IS NULL)
                OR (comparison_pdf IS NOT NULL AND octet_length(comparison_pdf) > 0
                    AND comparison_page_count IS NOT NULL AND comparison_page_count > 0)
            );
    END IF;
END $$;

GRANT SELECT, UPDATE ON end2end_suites TO :"app_user";

COMMIT;
\endif
