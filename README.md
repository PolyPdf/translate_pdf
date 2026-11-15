# Translate PDF

> Mind you this README is temporary and it should be replaced in the future for a more detailed README

Translate PDF extracts text from digital and scanned PDFs, translates it with a configured LLM, and writes a translated PDF with visual lettering. OCR, translations, page layout decisions, run settings, and cache metadata are persisted in PostgreSQL so a later run can reuse completed work.

## What it provides

- OCR for selectable text and scanned pages, using local OCR providers or a vision LLM.
- Per-page OCR and translation persistence, so interrupted or repeated runs can reuse completed pages.
- Visual layout and font decisions for the translated PDF.
- A completed-PDF cache keyed by the source document, model and rendering settings, prompts, and font assets.
- A `run.json` summary and complete `run.log` for each run, with durations, page counts, and LLM token usage by step.
- PostgreSQL persistence for reusable data; output artifacts and cached PDF files are exports, not the source of truth.

## Requirements

- Python 3.14
- [uv](https://docs.astral.sh/uv/)
- Docker Compose for the included PostgreSQL service, or a PostgreSQL 18 database
- A supported local or hosted LLM provider for translation and visual layout
- Tesseract only when using an OCR provider that depends on it

## Install and configure

Clone the repository, then copy the example configuration files:

```shell
git clone https://github.com/jnunez2301/translate_pdf.git
cd translate_pdf
cp .env.example .env
cp app-config.example.yml app-config.yml
uv sync
```

On Windows PowerShell, use `Copy-Item .env.example .env` and `Copy-Item app-config.example.yml app-config.yml` instead of `cp`.

Edit `.env` and set unique database passwords. The app reads `app-config.yml` from the current directory; paths in `global.paths` are relative to that file. See [the configuration guide](docs/docs/configuration.md) for all supported settings.

For hosted models, add credentials to `.env` and reference them in the YAML. This optional global block applies to every step and overrides matching local LLM settings:

```yaml
global:
  llm:
    model: openai/gpt-6-luna
    API_KEY_LLM: ${API_KEY_LLM}
```

Set `API_KEY_LLM=...` in `.env`. Keep secrets out of YAML and source control. For local Ollama models, start Ollama and pull the models named in `app-config.yml`.

## Mount and persist data

The included `docker-compose.yml` runs PostgreSQL; the Python application runs on the host. Compose mounts the SQL initialization scripts read-only and persists the database under `POSTGRES_DATA_DIR` (default `./data/db-data`). Set that variable in `.env` to an absolute host directory to choose a different storage location:

```dotenv
POSTGRES_DATA_DIR=/srv/translate-pdf/postgres
```

The application reads the PDF from `global.paths.input` and writes run folders under `global.paths.output`. These are normal host paths when running with `uv`; create them or point them to mounted storage. For example, if an external disk is mounted at `/mnt/pdfs`:

```yaml
global:
  document:
    name: sample
  paths:
    input: /mnt/pdfs/in
    output: /mnt/pdfs/out
```

Place `/mnt/pdfs/in/sample.pdf` there and the final PDF and run reports will appear under `/mnt/pdfs/out`. If packaging the Python app in a container, bind-mount the host input/output directories into that container at the paths configured above. The repository does not currently include an application container image.

Start the database:

```shell
docker compose up -d postgres
```

On first start, the SQL scripts initialize an empty database. For an existing database, apply new migrations explicitly; for example, the run report and token usage migration is:

```shell
docker compose exec postgres psql -U postgres -d translate_pdf -v ON_ERROR_STOP=1 -f /docker-entrypoint-initdb.d/07_run_metadata_token_usage.sql
```

Replace the database user and name if `.env` uses values other than the defaults. Stop the database cleanly before copying or backing up its mounted data directory.

## Run a translation

Set `global.document.name` to the input filename without `.pdf`, configure the source and target languages, then run:

```shell
uv run translate-pdf
```

The default input is `assets/input/MULTIPLE_PAGE_SCANNED.pdf`; the default output directory is `assets/output`. Each run gets a timestamped output folder. To run all steps again instead of reusing matching cached work, set `global.no_cache: true`.

Set `global.write_artifacts: false` to skip auxiliary OCR text and JSON files and the translation and rendering JSON reports. The final translated PDF, `run.json`, and `run.log` are still produced, and run results remain in PostgreSQL.

## Output and run statistics

A typical run folder looks like this:

```text
assets/output/20261115134324/
├── run.json
├── run.log
├── 20261115134324_TEXT2PDF.pdf
├── ocr2pdf.json
└── artifacts/
    ├── ocr2pdf/
    │   └── MULTIPLE_PAGE_SCANNED.txt
    ├── translation/
    │   └── translation.json
    └── text2pdf/
        └── text2pdf.json
```

`run.json` contains the safe configuration summary, overall token totals, per-step status, elapsed time, errors, and artifact paths. Translation reports include cached and translated page counts. Each step's JSON artifact also includes its `tokenUsage` object, for example:

```json
{
  "promptTokens": 12000,
  "completionTokens": 3100,
  "totalTokens": 15100,
  "calls": 24,
  "reportedCalls": 24
}
```

The counts are summed from provider responses. `reportedCalls` tells how many responses included token counts. Use prompt and completion totals with the selected provider's current model rates to estimate cost; rates and image-token billing differ by provider and can change, so the app records usage without hard-coding prices. OCR and rendering can report zero tokens when the selected path uses only local processing or cached results.

Reusable source documents and the completed-PDF cache are stored beside the output directory under `documents/`. PostgreSQL stores the authoritative run data and generated PDF bytes; files in output and cache directories are write-only exports.

## Application flow

```mermaid
flowchart TD
    A[Input PDF] --> B{Matching final PDF in PostgreSQL cache?}
    B -- Yes --> C[Export cached PDF and write cached run report]
    B -- No --> D[Hash and register source document]
    D --> E[Load completed OCR pages from PostgreSQL]
    E --> F[Extract missing pages and persist OCR results]
    F --> G[Load completed translations from PostgreSQL]
    G --> H[Translate missing pages and persist translations]
    H --> I[Plan visual layout and render translated PDF]
    I --> J[Persist generated PDF and cache metadata in PostgreSQL]
    J --> K[Write final PDF, run.json, and run.log]
    F --> L[Write optional OCR artifacts]
    H --> M[Write optional translation artifact]
    I --> N[Write optional rendering report]
```

## Documentation

- [Installation guide](docs/docs/getting-started/installation.md)
- [Configuration reference](docs/docs/configuration.md)
- [Run locally](docs/docs/guides/run-locally.md)
- [Use hosted LLM providers](docs/docs/guides/external-llms.md)

To preview the Docusaurus documentation site, install Node.js 20 or newer, then run `npm install` and `npm run start` from `docs/`.
