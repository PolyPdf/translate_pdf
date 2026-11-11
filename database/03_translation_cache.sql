-- Add per-page translation cache fields to existing databases.
BEGIN;

ALTER TABLE translations
    ADD COLUMN IF NOT EXISTS source_language VARCHAR(35);

ALTER TABLE translations
    ADD COLUMN IF NOT EXISTS span_translations JSONB;

-- Existing rows predate source-language-aware cache keys and cannot be reused
-- for a specific source language.
UPDATE translations
SET source_language = 'und'
WHERE source_language IS NULL;

UPDATE translations
SET span_translations = '[]'::jsonb
WHERE status = 'COMPLETED'
  AND translated_content IS NOT NULL
  AND span_translations IS NULL;

ALTER TABLE translations
    ALTER COLUMN source_language SET NOT NULL;

ALTER TABLE translations
    DROP CONSTRAINT IF EXISTS uq_translation_version;

ALTER TABLE translations
    ADD CONSTRAINT uq_translation_version UNIQUE (
        page_id,
        language_id,
        source_language,
        source_sha256,
        llm_model,
        prompt_version
    );

DO $$
BEGIN
    ALTER TABLE translations
        ADD CONSTRAINT chk_translation_source_language_ascii
        CHECK (octet_length(source_language) = char_length(source_language));
EXCEPTION
    WHEN duplicate_object THEN NULL;
END
$$;

ALTER TABLE translations
    DROP CONSTRAINT IF EXISTS chk_translation_completed;

ALTER TABLE translations
    ADD CONSTRAINT chk_translation_completed
    CHECK (
        status <> 'COMPLETED'
        OR (
            translated_content IS NOT NULL
            AND span_translations IS NOT NULL
        )
    );

INSERT INTO languages (language_tag, language_name)
VALUES
    ('eng', 'English'),
    ('jpn', 'Japanese'),
    ('spa', 'Spanish')
ON CONFLICT (language_tag) DO UPDATE
SET language_name = EXCLUDED.language_name;

COMMIT;
