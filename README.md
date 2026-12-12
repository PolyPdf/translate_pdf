<p>
  <img src="docs/assets/logo.webp" alt="TranslatePDF: translate any document to any language" width="600">
</p>

# Translate PDF

Translate PDF is a Python tool and SDK that translates digital and scanned PDFs. It extracts text using native PDF parsing or OCR, translates it with a local or hosted LLM, and produces a new PDF with the translation lettered into the page layout. OCR results, translations, layout decisions, run settings, and cache metadata are persisted in PostgreSQL so a later run can reuse completed work and reduce token usage.

- Source and target languages are `Language` members, such as `Language.JAPANESE` or `Language.FRENCH`. See [supported languages](https://github.com/Translafolio/translate_pdf_docs/blob/main/docs/sdk/configuration.md#languages) for the list and which OCR providers read each script.
- Input PDFs are limited to 200 MiB and 1,500 pages.
- The bundled fonts are Montserrat, Noto Sans, Noto Sans JP, and Roboto. Characters that no font covers are written as `?`, so add fonts before translating into scripts such as Korean, Arabic or Thai.

## Requirements

- Python 3.14 and [uv](https://docs.astral.sh/uv/)
- PostgreSQL (the included Compose file starts it with Docker)
- A model supported by LiteLLM: a local one, such as through Ollama, or a hosted one with an API key
- Tesseract language data, only for the `PYMUPDF`, `PYMUPDF4LLM` and `RAPIDTESS` extraction providers

## Run

From the repository root, prepare the local configuration and start the database:

```shell
cp .env.example .env
uv sync
docker compose up -d
```

Set the database passwords in `.env` before the first start. For a hosted model, also set `API_KEY_LLM`.

The `translate-pdf` command is configured in Python, in [`src/translate_pdf/main.py`](src/translate_pdf/main.py):

- `RUN_END2END`: when `True`, the command runs the [benchmark](#end-to-end-benchmarks) instead of translating your document. Set it to `False` to translate.
- `DOCUMENT_NAME`: the input filename without `.pdf`.
- `INPUT_DIRECTORY` and `OUTPUT_DIRECTORY`: default to `data/assets/input` and `data/assets/output`.
- `SOURCE_LANGUAGE` and `TARGET_LANGUAGE`: `Language` members. OCR reads the source language.
- `OCR_PROVIDER`: the extraction provider.
- `OCR_MODEL`, `TRANSLATION_MODEL` and `LETTERING_MODEL`: the models that read pages (with `LLM_OCR`), translate text, and place it on the page.
- `FONTS_DIRECTORY` and `PRESERVE_STYLE`: PDF appearance.

Put the input PDF in the input directory, then run:

```shell
uv run translate-pdf
```

The translated PDF and run reports are written under the output directory.

## End-to-end benchmarks

The developer benchmark runs OCR, translation, and PDF rendering on sample documents with reference translations. The Compose database already includes the benchmark tables.

With `RUN_END2END = True`, `uv run translate-pdf` runs the benchmark with the processing values in `main.py`. Edit `END2END_CASES`, `END2END_REPETITIONS`, and the score thresholds to choose what runs. `END2END_FINAL_LANGUAGE` must match the language of the reference translations, which is Spanish for the sample manifest.

To run the full sample manifest with the default settings instead:

```shell
uv run --env-file .env python -m translate_pdf.end2end
```

The defaults use RapidOCR, the local `ollama_chat/translategemma:12b` model for translation, and `ollama_chat/gemma4:12b` for lettering. Results are written under `data/end2end`.

## Install as an SDK

From your application project's root, install a release tag with uv:

```shell
uv add git+https://github.com/Translafolio/translate_pdf --tag v0.3.1
```

`v0.3.1` takes language strings such as `"eng"`; `Language` members arrive in version 0.3.2, which is not released yet.

Or follow the latest commit on `main`:

```shell
uv add git+https://github.com/Translafolio/translate_pdf --branch main
```

uv records the selected commit in `uv.lock`. To update a project that follows `main`, run `uv lock --upgrade-package translate-pdf`.

See the [SDK guide](https://github.com/Translafolio/translate_pdf_docs/blob/main/docs/sdk/sdk.md) for how to use it from Python, including database setup.
