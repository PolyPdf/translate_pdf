# Project Instructions

## General files

- Never modify the README unless asked
- Never suppress or bypass SonarQube, linting, formatting, or type-checking rules (`NOSONAR`, `noqa`, `type: ignore`, `pylint: disable`, etc.).
- Never modify quality configurations, exclusions, or rule severity to circumvent violations.
- Fix the root cause instead of masking errors or weakening type safety.

## Database SQL

- Keep database bootstrap scripts organized by purpose:
  - `database/00_init.sql` creates the application role.
  - `database/01_schema.sql` creates core enums, tables, indexes, functions, triggers, and grants.
  - `database/03_data.sql` inserts or updates seed data required by the application.
  - `database/04_end2end.sql` creates benchmark tables and grants unconditionally.
- Put core schema changes in `01_schema.sql`, required seed data in `03_data.sql`, and end-to-end-only objects in `04_end2end.sql`. Do not add separate numbered migration files.
- Keep seed inserts out of `01_schema.sql` and create the schema before inserting seed data.
- Treat these scripts as fresh-database bootstrap files executed in filename order by PostgreSQL Compose initialization; they do not upgrade existing databases.
- Any change to a SQL file under `database/` must also update `database/setup_server.sql` in the same task. It is the
  manual-setup copy of these scripts and Compose does not execute it.

## Persistence and artifacts

- Artifacts are write-only outputs for users. Never read an artifact to recover
  state, continue processing, populate a cache, or pass data to another step.
- Persist all reusable processing data in PostgreSQL, including OCR results,
  translations, LLM layout/font decisions, run settings, and cache metadata.
- Persist generated PDF bytes in PostgreSQL before reusing them. Cached PDFs on
  disk are write-only exports, not a source of truth; recreate them from the database.
- Pass newly generated data in memory and persist it directly, without reading
  it back from an output file. Original input documents, configuration, and font
  assets may be read normally.

## Python

- Use Python 3.14 and the `src/` layout.
- Do not add argparse arguments this will be used as a library instead
- Keep `translate_pdf.main:main` as the application entry point.
- Keep feature specific constants and model classes under `src/translate_pdf/<feature>/model/`.
- Keep code shared across features under `src/translate_pdf/shared/<feature>/`.
- Organize each shared feature with its own `model/` and `utils/` directories.
- Keep shared constants and model classes under
  `src/translate_pdf/shared/<feature>/model/`.
- Keep each class in its own file unless the classes are tightly related. For example,
  `ProductType` may live alongside `Product`, but unrelated classes must have separate files.
- Keep each OCR configuration class in its own model file;
- Keep `constant.py` limited to module-level constant values.
- Keep utilities by feature under `src/translate_pdf/<feature>/utils/`.
- Keep shared utilities under `src/translate_pdf/shared/<feature>/utils/`.
- Each utility feature must have its own module under `utils/`.
- Never use `Any`. Use concrete types, `TypedDict`, `Protocol`, or another explicit type.
- Never use "# type: ignore[import-not-found]"
- Preserve the existing behavior and user changes unless the task explicitly requires a change.

## Logging

- Use the standard library `logging` API through the shared logging configuration.
- Put values that must be visible in the console directly in the message using lazy `%s`
  placeholders; do not rely on `extra` for human-readable log details.
- Never log extracted document text or other sensitive document contents.

## Tests

- Tests should only be created when asked, never write a test for a new file or existing file unless we specified that
  we wanted to create a test
- Tests should mimic the original code scaffolding
- To verify test coverage use `uv run test-cov`
- Test should reach 100% coverage

## Required Checks

Run these commands at the end of every coding task, after all edits are complete:

```bash
mypy src
ruff check .
```

Fix all reported errors before considering the task complete. If either command is unavailable,
report that clearly instead of skipping the check silently.
