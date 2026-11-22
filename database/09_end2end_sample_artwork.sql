-- Preserve generated fixture artwork and its generation prompt before reuse.
\getenv end2end_enabled DEV_MODE
\if :end2end_enabled
\getenv app_user APP_USER

BEGIN;

CREATE TABLE IF NOT EXISTS end2end_sample_artwork (
    sha256 BYTEA PRIMARY KEY CHECK (octet_length(sha256) = 32),
    name TEXT NOT NULL,
    content BYTEA NOT NULL CHECK (octet_length(content) > 0),
    prompt TEXT NOT NULL,
    generator TEXT NOT NULL DEFAULT 'image_gen',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

GRANT SELECT, INSERT ON end2end_sample_artwork TO :"app_user";

COMMIT;
\endif
