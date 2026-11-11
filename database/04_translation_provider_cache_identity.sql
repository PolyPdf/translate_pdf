-- Include the translation provider configuration in cache identity.
-- Legacy rows receive an unknown fingerprint and will not match a configured
-- provider until they are translated again.
BEGIN;

ALTER TABLE translations
    ADD COLUMN IF NOT EXISTS provider_sha256 BYTEA;

UPDATE translations
SET provider_sha256 = decode(repeat('00', 32), 'hex')
WHERE provider_sha256 IS NULL;

ALTER TABLE translations
    ALTER COLUMN provider_sha256 SET NOT NULL;

ALTER TABLE translations
    DROP CONSTRAINT IF EXISTS uq_translation_version;

ALTER TABLE translations
    ADD CONSTRAINT uq_translation_version UNIQUE (
        page_id,
        language_id,
        source_language,
        source_sha256,
        provider_sha256,
        llm_model,
        prompt_version
    );

DO $$
BEGIN
    ALTER TABLE translations
        ADD CONSTRAINT chk_translation_provider_sha256_len
        CHECK (octet_length(provider_sha256) = 32);
EXCEPTION
    WHEN duplicate_object THEN NULL;
END
$$;

COMMIT;
