---
title: End-to-end translation benchmarks
---

# End-to-end translation benchmarks

The developer suite runs the application's OCR, translation, and PDF-rendering steps against sample PDFs with known source text and Spanish reference translations. It records fidelity scores, confidence, time, tokens, and a landscape comparison PDF ending with a score summary table.

## Enable developer mode

Set `DEV_MODE=True` in the repository's `.env` before PostgreSQL initializes. Compose passes that value to the benchmark schema script; the Python runner reads the `.env` file directly.

Start the database after configuring the file.

```bash
docker compose up -d --wait postgres
```

On first startup with an empty data directory, Compose runs `00_init.sql`, `01_schema.sql`, `03_data.sql`, and `04_end2end.sql` in filename order. The schema script creates the application tables and persistent visual-layout decision cache. The separate end-to-end script creates benchmark tables only when `DEV_MODE=True`. These files bootstrap new databases; they do not upgrade an existing database schema.

For PostgreSQL managed outside Compose, provide `APP_USER`, `APP_PASSWORD`, and `DEV_MODE=True`, then run those four SQL files in order with an administrator account.

Disabled `DEV_MODE` skips benchmark schema creation and causes the benchmark command to exit with status 2. Turning it off preserves stored benchmark data.

## Configure the suite

Add an `end2end` section to `app-config.yml`. The top-level `ocr`, `translation`, and `text2pdf` sections supply the processing steps. Each sample's `source_language` is applied to its OCR and translation steps; all other OCR settings, including provider, thresholds, workers, and model, come from the normal application configuration. Set `end2end.final_language` as the shared destination language for the suite.

```yaml
end2end:
  paths:
    manifest: src/translate_pdf/end2end/samples/suite.json
    results: data/end2end
  final_language: spa
  file: null # One PDF filename, instead of selecting cases.
  cases: [
    digital-facts,
    # dialogue-synonyms,
  ]
  repetitions: 3
  minimum_score: 90
  maximum_drop: 2
  baseline_suite_id: null
  judge:
    model: ollama_chat/gemma3:4b
    API_KEY_LLM: null
    api_base: http://localhost:11434
    context_window_tokens: null
    max_output_tokens: 1024
```

Set `judge: null` to use deterministic word scoring. The judge settings are independent of the models configured for the processing steps. Relative benchmark paths resolve from the repository root, including when the command starts from `docs/`.

The default manifest contains eleven samples covering regular and scanned text, horizontal and vertical writing, manga/manhwa, and scientific papers with figures. Each sample specifies its source language and expected translations. The runner uses only the PDF files named by case entries in the manifest; it does not scan `samples/` for files. Other files in that directory, such as artwork assets, are not run as samples. The configured final language must match the language used by those reference translations. OCR language is selected per sample while the normal OCR provider and other settings are reused.

Regular application runs cache OCR, translation, and visual-layout results in PostgreSQL. The end-to-end suite bypasses OCR, translation, and visual-layout cache reads for every repetition so it can measure fresh model output. Each attempt still records its own processing results and PDF; fresh OCR and translation results refresh their reusable cache entries.

## Select cases and run

Use `end2end.cases` to run one or more case names or PDF filenames from the manifest. The bundled manifest currently provides these choices:

| Case name | PDF filename |
| --- | --- |
| `digital-facts` | `digital-facts.pdf` |
| `scanned-notice` | `scanned-notice.pdf` |
| `dialogue-synonyms` | `dialogue-synonyms.pdf` |
| `multipage-report` | `multipage-report.pdf` |
| `japanese-dialogue` | `japanese-dialogue.pdf` |
| `scientific-essay` | `scientific-essay.pdf` |
| `manga-vertical` | `manga-vertical.pdf` |
| `manhwa-horizontal` | `manhwa-horizontal.pdf` |
| `vertical-japanese` | `vertical-japanese.pdf` |
| `scientific-response-study` | `scientific-response-study.pdf` |
| `scientific-cohort-study` | `scientific-cohort-study.pdf` |

For example, set `end2end.cases: [digital-facts]` for one sample, or `end2end.cases: [digital-facts, dialogue-synonyms]` for two. Use `end2end.file: manga-vertical.pdf` to select one PDF by filename instead. Choose either `file` or `cases`, not both. Leave both as `null` to run every sample in the manifest.

The default command reads the repository's `app-config.yml` and runs every case listed in the configured manifest.

```bash
uv run python -m translate_pdf.end2end
```

To run one file, set `end2end.file: manga-vertical.pdf`. For multiple samples, use `end2end.cases: [digital-facts, dialogue-synonyms]`. Choose one selection method. Set both to `null` for the full corpus.

Use `E2E_APP_CONFIG` to select a different application YAML file. For a lightweight local check, configure the OCR LLM, translation LLM, lettering LLM, and optional judge to use an installed `ollama_chat/gemma3:4b` model in that file. Image-based OCR and lettering require a vision-capable provider.

## Review a run

All generated benchmark files go under `end2end.paths.results`, defaulting to `data/end2end/` in the repository root. A model folder contains readable run directories identifying the UTC start time, selected sample or batch size, repetition count, and database suite ID.

```text
data/end2end/
  ollama_chat_gemma3_4b/
    2026-11-22_16-30-00Z_batch-2-samples_1-repeats_suite-5/
      app-config.json
      report.json
      end2end.log
      comparison.pdf
      output/
        digital-facts/repetition-01.pdf
        dialogue-synonyms/repetition-01.pdf
      steps/
```

| File | Contents |
| --- | --- |
| `app-config.json` | Public application and benchmark settings, case selection, and code version. |
| `report.json` | Per-attempt and per-page results, aggregate scores, confidence, timing, tokens, and artifact paths. |
| `end2end.log` | Application logs for the full run, including OCR workers, translation, rendering, evaluation, and completion or failure. |
| `comparison.pdf` | Every original/translated page pair, followed by summary tables for all attempts. |
| `output/` | Each rendered translation, including outputs that fail a quality gate. |
| `steps/` | Individual pipeline run files and source-document exports. |

The model folder's `app-config.json` and `report.json` describe its latest run. The report identifies the active run directory and log path. Logs include operational metadata and error types. Extracted document text is excluded from log messages.

## How processing and scoring work

1. The manifest defines original PDFs, expected page text, accepted translations, synonym groups, and required literal terms. The database stores immutable case revisions.
2. Each repetition bypasses cached OCR, translation, and visual-layout decisions and runs the configured processing steps fresh. The OCR configuration is used as supplied. Fresh OCR and translation results are stored in PostgreSQL for later application runs.
3. The suite evaluates OCR, translated text, and text extracted from the output PDF. The default word score is `100 * max(0, 1 - errors / reference_words)`. Errors are substitutions, omissions, and additions. Exact matches and approved synonyms count as correct, using the best accepted reference. Japanese OCR uses character units.
4. All three stages must meet `minimum_score`. Required terms and page-count checks must pass too. An optional LLM judge supplies semantic scores for translation and output text. Its confidence is a self-assessment.
5. The final PDF places originals and translations side by side on landscape pages. Its last pages contain a table with each sample, repetition, OCR score, translation score, PDF score, confidence, duration, tokens, pass/fail status, and assessment. Missing outputs and failed checks are included.
6. Each attempt's settings, processing results, scores, and PDF bytes are stored in PostgreSQL. Comparison generation reads those database bytes. PDF and JSON files are write-only exports.

The summary labels an attempt Excellent when its three scores are at least 95 and all checks pass. Other passing attempts meet the configured quality threshold. Failed gates and baseline regressions are identified for review.

The report separates pipeline time and tokens from judge usage. Token-reporting coverage identifies calls where the provider omitted usage. Review the comparison pages to assess clipping, artwork, and visual placement.

## Compare versions

Set `end2end.baseline_suite_id` to a completed suite ID from a previous report. A case fails regression checks when its mean OCR, translation, or PDF score drops by more than `maximum_drop` points. Absolute thresholds still apply to each attempt. Baselines require matching case revisions, scorer versions, and judge settings.

The suite records the Git revision, working-tree state, Python/package versions, and public model settings. Preserve the PostgreSQL database to retain the history.

## Configuration reference

| Setting | Default | Purpose |
| --- | --- | --- |
| `end2end.paths.manifest` | Bundled `samples/suite.json` | Case definitions and expected translations. |
| `end2end.paths.results` | `data/end2end` | Generated benchmark files. |
| `end2end.final_language` | `spa` | Destination language used for every sample. |
| `end2end.file` | `null` | One PDF filename. |
| `end2end.cases` | `null` | List of case names or PDF filenames. |
| `end2end.repetitions` | `3` | Fresh OCR, translation, and visual-layout processing attempts per case. |
| `end2end.minimum_score` | `90` | Required OCR, translation, and PDF score. |
| `end2end.maximum_drop` | `2` | Allowed decrease in a case's mean baseline score. |
| `end2end.baseline_suite_id` | `null` | Prior suite for regression checks. |
| `end2end.judge` | `null` | Independent LLM settings for semantic scoring. |

Exit status 0 means the suite passed, 1 means quality or pipeline checks failed, and 2 means setup, configuration, or infrastructure prevented completion. The library entry point is `translate_pdf.end2end.runner.run_suite(config, ...)`, using the same `AppConfig.end2end` settings and optional keyword overrides.
