-- Add OCR cache fields to databases created before per-page recovery was added.
BEGIN;

ALTER TABLE document_pages
    ADD COLUMN IF NOT EXISTS extraction_config_sha256 BYTEA;

ALTER TABLE document_pages
    ADD COLUMN IF NOT EXISTS page_metadata JSONB;

-- Existing rows do not have a known configuration and must be re-extracted.
UPDATE document_pages
SET extraction_config_sha256 = decode(repeat('00', 32), 'hex')
WHERE extraction_config_sha256 IS NULL;

ALTER TABLE document_pages
    ALTER COLUMN extraction_config_sha256 SET NOT NULL;

DO $$
BEGIN
    ALTER TABLE document_pages
        ADD CONSTRAINT chk_page_extraction_config_sha256_len
        CHECK (octet_length(extraction_config_sha256) = 32);
EXCEPTION
    WHEN duplicate_object THEN NULL;
END
$$;

COMMIT;
