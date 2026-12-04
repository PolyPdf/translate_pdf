---
id: configuration
title: Configuration
sidebar_position: 2
---

# Configuration

The app reads `app-config.yml` from the current working directory. Start with the repository's `app-config.example.yml`. The YAML format has no version field; unknown or misspelled properties are rejected.

Relative paths are resolved from the directory containing `app-config.yml`. A `.env` file beside the config is loaded automatically, and shell environment variables take precedence. Database connection settings belong in `.env`, not in `app-config.yml`.

The sections below document every property accepted by the current config parser.

Use one value from each options table. The defaults describe what the app uses when a property is omitted.

## Sample app-config.yml

Copy this local example into `app-config.yml` at the repository root. It uses Ollama at `http://localhost:11434` for translation and lettering, plus RapidOCR for scanned text. Make sure Ollama is running and has the named models available. To use a hosted provider, see [Using external LLMs](guides/external-llms.md).

```yaml
global:
  no_cache: false
  write_artifacts: true
  document:
    name: MULTIPLE_PAGE_SCANNED
  paths:
    input: assets/input
    output: assets/output
ocr:
  provider: rapidocr
  language: jpn
  dpi: medium
  max_workers: 2
  minimum_extracted_text_length: 3
  minimum_drawing_count_for_ocr: 100
  minimum_image_coverage_for_ocr: 0.5
  llm:
    model: ollama_chat/gemma4:12b
    API_KEY_LLM: null
    api_base: http://localhost:11434
    context_window_tokens: null
    max_output_tokens: null

translation:
  provider: litellm
  llm:
    model: ollama_chat/translategemma:12b
    API_KEY_LLM: null
    api_base: http://localhost:11434
    context_window_tokens: null
    max_output_tokens: null
  source_language: jpn
  target_language: eng

text2pdf:
  llm:
    model: ollama_chat/gemma4:12b
    API_KEY_LLM: null
    api_base: http://localhost:11434
    context_window_tokens: null
    max_output_tokens: null
  layout: null
  font_selection: null
  preserve_style: true
  background_color: "#000000"
  background_opacity: 0.95
  text_color: "#f2f2f2"
  font_family: null
  font_size: null
  box_padding_rem: 0.3
  font_selection_model: null
  font_selection_api_base: null
  fonts_directory: fonts
```

## Global properties

`global` contains settings shared by the whole run: cache behavior, artifact writing, document name, input/output paths, and optional LLM overrides.

### global.no_cache

**Default:** `false`

| Value | Behavior |
| --- | --- |
| `false` | Reuse matching cached results when available. |
| `true` | Run OCR, translation, and rendering again. Refresh the completed-PDF cache after a successful run. |

### global.write_artifacts

**Default:** `true`

| Value | Behavior |
| --- | --- |
| `true` | Write the OCR text and JSON reports, translation JSON, and text-to-PDF JSON report. |
| `false` | Skip those auxiliary step artifacts. The final translated PDF, `run.json`, and `run.log` are still written. Step results and token usage remain in PostgreSQL. |

This setting controls optional output files; it does not disable database persistence or the final PDF.

Rendering always uses visual lettering. Choose a model that accepts page images.

### global.document.name

PDF filename without the `.pdf` extension. Defaults to `MULTIPLE_PAGE_SCANNED`; with the default input folder, the app reads `assets/input/MULTIPLE_PAGE_SCANNED.pdf`.

### global.paths.input

Input directory. Defaults to `assets/input`. The PDF filename is formed from `global.document.name` plus `.pdf`.

### global.paths.output

Output directory for the translated PDF. Defaults to `assets/output`.

Both paths accept absolute paths or paths relative to the config file's directory. `global.paths` accepts only `input` and `output`.

### global.llm

Optional shared LLM configuration. Any field provided here overrides the same field in every LLM configuration, including OCR, translation, and text rendering. Fields omitted here continue to use their local value or default. For example:

```yaml
global:
  llm:
    model: openai/gpt-6-luna
    API_KEY_LLM: ${API_KEY_LLM}
```

The supported fields are the [LLM properties](#llm-properties). Values set here override the matching fields in every per-step LLM configuration.

## ocr properties

### ocr.provider

**Default:** `rapidocr`

| Value | Extraction and OCR |
| --- | --- |
| `rapidocr` | PyMuPDF4LLM extraction with RapidOCR when OCR is needed. |
| `rapidtess` | PyMuPDF4LLM extraction with RapidTess when OCR is needed. |
| `pymupdf` | PyMuPDF text extraction with OCR when needed. |
| `pymupdf4llm` | PyMuPDF4LLM layout extraction with Tesseract OCR when needed. |
| `llm_ocr` | LiteLLM sends rendered page images to the configured vision model. See the [LiteLLM provider list](https://docs.litellm.ai/docs/providers) for provider prefixes and configuration details. |

The `llm_ocr` option requires an image-capable model configured under `ocr.llm`. Model names and provider settings follow [LiteLLM's provider configuration](https://docs.litellm.ai/docs/providers). If bounding-box evaluation fails with the LLM, OCR falls back to RapidOCR.

### ocr.language

**Default:** `jpn` (Japanese)

Language of the source PDF. Use either the code or the name in the table.

| Language | Code | Accepted name |
| --- | --- | --- |
| English | `eng` | `english` |
| Japanese | `jpn` | `japanese` |
| Spanish | `spa` | `spanish` |

### ocr.dpi

**Default:** `medium` (300 DPI)

Resolution used to render pages for OCR. Use either the name or the numeric DPI value.

| Name | DPI |
| --- | --- |
| `low` | `150` |
| `medium_low` | `200` |
| `medium` | `300` |
| `medium_high` | `450` |
| `high` | `600` |

Higher resolution can help with small text but takes more time and memory.

### ocr.max_workers

Positive integer number of page-processing workers. Defaults to `2`. Increase it to use more local processing capacity; more workers can also increase memory use and simultaneous requests to an LLM provider.

### ocr.minimum_extracted_text_length

Non-negative integer; defaults to `3`. A mostly raster page with less embedded text than this is considered a candidate for OCR. This threshold does not apply to pages whose drawings indicate outlined visual text.

### ocr.minimum_drawing_count_for_ocr

Non-negative integer; defaults to `100`. OCR is forced when a page contains at least this many vector drawings. Set lower to trigger OCR on pages with fewer drawings, or higher to make this condition less sensitive.

### ocr.minimum_image_coverage_for_ocr

Number from `0` to `1`; defaults to `0.5`. On a page with fewer native characters than `ocr.minimum_extracted_text_length`, OCR is used when an image covers at least this fraction of the page. For example, `0.5` means an image covers half the page area.

### ocr.llm

LLM settings for the `llm_ocr` provider. The model must accept image input and use a model name and provider configuration supported by [LiteLLM](https://docs.litellm.ai/docs/providers). Its available properties are described under [LLM properties](#llm-properties).

Use `ocr.llm` for new configs. The former `ocr.llm_ocr` name is still accepted for existing configs, but do not set both names.

## translation properties

### translation.provider

Translation provider. The only currently supported value is `litellm`, which defaults when the property is omitted.

### translation.source_language

Source language tag. If omitted, the OCR language is used. It accepts an ASCII tag up to 35 characters, such as `jpn`.

### translation.target_language

**Default:** `eng` (English)

The seed includes these existing application aliases:

| Tag | Target language |
| --- | --- |
| `eng` | English |
| `jpn` | Japanese |
| `spa` | Spanish |

It also seeds the 55 regionalized target tags from TranslateGemma's evaluation set. Their full tag/name mapping is in `database/03_data.sql`. Register other target tags there before using them with a different model.

`translation.llm` accepts the [LLM properties](#llm-properties).
For existing configs, translation LLM properties may also remain directly under `translation`.

## LLM properties

These properties are shared by the following LLM configuration objects:

| Config location | Purpose |
| --- | --- |
| `ocr.llm` | Read page images when `ocr.provider` is `llm_ocr`. |
| `translation.llm` | Translate extracted text. |
| `text2pdf.llm` | Shared model for lettering layout and font decisions. |
| `text2pdf.layout` | Override the model for visual layout. |
| `text2pdf.font_selection` | Override the model for font recommendations. |

### model

LiteLLM model identifier. Use the provider's expected prefix, for example `openai/gpt-4.1`, `anthropic/claude-sonnet-5-5`, or `ollama_chat/gemma4:12b`. These defaults apply when the configuration object is present and omits `model`:

| Config location | Default model |
| --- | --- |
| `ocr.llm` | `ollama_chat/gemma4:12b` |
| `translation.llm` | `ollama_chat/translategemma:12b` |
| `text2pdf.llm` | The configured `ocr.llm.model` |
| `text2pdf.layout` | The configured `ocr.llm.model` |
| `text2pdf.font_selection` | The configured `translation.llm.model` |

Omitting an optional `text2pdf` LLM object, or setting it to `null`, uses the fallbacks described in its property section below.

### API_KEY_LLM

Optional key for this specific LLM setting.

| Value | Behavior |
| --- | --- |
| Omitted | Use `global.llm.API_KEY_LLM` when set; otherwise LiteLLM can use the provider's standard environment variable. |
| `null` | Let LiteLLM use the provider's standard environment variable when no global key is set. A global key overrides this value. |
| `${VARIABLE}` | Read a separate key from the environment, for example `${ANTHROPIC_API_KEY}`. An unset or empty variable is a configuration error. |
| Non-empty string | Use the string directly as this setting's key. |

### api_base

Optional custom API endpoint. An explicit URL overrides the default, which is selected from the model prefix:

| Model prefix | Endpoint when `api_base` is omitted or `null` |
| --- | --- |
| `ollama/` or `ollama_chat/` | `http://localhost:11434` |
| `deepseek/` | `https://api.deepseek.com` |
| Other providers | LiteLLM's provider default |

Set a URL here for a compatible gateway or alternate endpoint.

### context_window_tokens

Optional positive integer input context limit. Defaults to `null`, which leaves the limit to the provider/model configuration. If `max_output_tokens` is also set, the context window must be larger than the output limit.

### max_output_tokens

Optional positive integer output limit. Defaults to `null`, which leaves the limit to the provider/model configuration. When both token limits are set, this value must be lower than `context_window_tokens`.

## text2pdf properties

### text2pdf.llm

Optional shared LLM configuration for lettering layout and font decisions. Visual lettering is always active, so choose a model that supports images. If omitted, the relevant rendering tasks use their normal translation/OCR model fallbacks. Values in `global.llm` override matching values here.

### text2pdf.layout

Optional LLM configuration that overrides the model used for visual layout. Set to `null` or omit it to use `text2pdf.llm`, then the OCR model/key fallback.

### text2pdf.font_selection

Optional LLM configuration that overrides font recommendations. Set to `null` or omit it to use `text2pdf.llm`, then the translation model/key fallback.

Each of these objects accepts the [LLM properties](#llm-properties).

### text2pdf.preserve_style

**Default:** `true`

| Value | Behavior in visual lettering modes |
| --- | --- |
| `true` | Preserve source text colors, emphasis, and alignment where possible. The renderer samples the page around each erased text region to match its background. |
| `false` | Apply `text2pdf.background_color` and `text2pdf.text_color`. |

Explicit font and size settings are respected with either value.

### text2pdf.background_color

Hex color in `#RRGGBB` format; defaults to `#000000`. Used to cover original lettering when source style is not preserved.

### text2pdf.background_opacity

Number from `0` (transparent) to `1` (opaque); defaults to `0.95`. Controls the opacity of the lettering background fill.

### text2pdf.text_color

Hex color in `#RRGGBB` format; defaults to `#f2f2f2`. Used for rendered translations when source style is not preserved.

### text2pdf.font_family

Optional non-empty font family name. Defaults to `null`, allowing the app to select a suitable font from the configured font assets.

### text2pdf.font_size

Optional positive number. Defaults to `null`, allowing the app to size the text to its region.

With automatic sizing, the renderer uses the dominant visible PDF font size in the source region as a ceiling when it can measure one. For a span written mainly in a non-Latin script in either language, an unmeasurable source uses a 16 pt ceiling. The renderer measures the translated text in the selected font and reduces the size as needed to fit the padded box. On plain text pages where the original glyphs identify distinct vertical source columns, the renderer turns Latin translations 90° counterclockwise and centers each one in its original column. This also applies with an explicit font size.

On black-on-white scans with a single column of evenly spaced, left-aligned Latin text, the renderer checks the OCR boxes against the visible ink. If each row matches and every translation fits at a common size, the renderer uses the measured rows for placement and erasure. An explicit `font_size` takes precedence. Other pages use the visual layout plan.

### text2pdf.box_padding_rem

Non-negative number; defaults to `0.3`. Controls padding between rendered text and its lettering box, in `rem` units.

### text2pdf.fonts_directory

Directory containing fonts for rendering. Defaults to `fonts`; relative paths are resolved from the config file's directory.

### text2pdf.font_selection_model

Legacy optional model-only font selection override. Prefer `text2pdf.font_selection`, which supports the full LLM settings including credentials and token limits.

### text2pdf.font_selection_api_base

Legacy optional API endpoint for `font_selection_model`. Prefer setting `api_base` in `text2pdf.font_selection`.

For tight regions, the renderer tries compact line spacing and smaller type before leaving the source lettering in place. On scans, it uses OCR bounds to repair isolated erase regions when the source image confirms missed ink on a mostly uniform background. For provider examples and credentials, see [Using external LLMs](guides/external-llms.md).

## End-to-end developer configuration

The optional `end2end` section configures benchmark paths, sample selection, repetitions, score thresholds, baselines, and an independent LLM judge. The benchmark uses the top-level `ocr`, `translation`, and `text2pdf` settings for its processing steps. Relative benchmark paths resolve from the repository root.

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
  judge: null
```

Set either `file` or `cases` to run a subset; do not set both. The [end-to-end guide](guides/end-to-end.md) lists the available cases and PDFs and covers database setup, judge configuration, commands, scoring, and output details. Set `DEV_MODE=True` in the repository's `.env` to enable benchmarks and their database schema. The runner reads that file directly.
