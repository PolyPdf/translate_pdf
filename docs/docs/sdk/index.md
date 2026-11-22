---
title: Using the SDK
sidebar_position: 1
---

# Using the SDK

The command line application is one way to run Translate PDF. You can also call the same processing steps from Python and build a workflow around them.

## How a run works

The workflow has three steps:

1. **OCR and extraction** reads the PDF, creates a processing run in PostgreSQL, and returns metadata containing its `run_id`.
2. **Translation** uses that `run_id` to load extracted text, translate it, and save the results.
3. **PDF rendering** uses the same `run_id` to load the OCR and translation results and write the translated PDF.

The `run_id` connects the steps and their persisted data. Configure PostgreSQL and model credentials in the environment, and configure the document, providers, languages, and output paths in `app-config.yml`. See the [configuration guide](../configuration.md) for the available settings.

## Run the steps from Python

This example follows the workflow in `translate_pdf.main`, with CLI cache handling and error checks omitted for clarity:

```python
from translate_pdf.ocr2pdf.ocr2pdf import run_ocr2pdf_step
from translate_pdf.ocr2pdf.providers.ocr_provider_factory import OcrProviderFactory
from translate_pdf.shared.config.utils.app_config import (
    load_app_config,
    summarize_app_config,
)
from translate_pdf.shared.document.model.document_type import DocumentType
from translate_pdf.shared.file_context.model.file_context import FileContext
from translate_pdf.shared.logging.utils.logging_config import configure_logging
from translate_pdf.shared.output.utils.output import generate_run_path
from translate_pdf.shared.write_run_metadata.model.constant import RUN_LOG_FILE_NAME
from translate_pdf.shared.write_run_metadata.utils.run_metadata import (
    write_initial_run_metadata,
)
from translate_pdf.text2pdf.text2pdf import run_text2pdf_step
from translate_pdf.translate.providers.translation_provider_factory import (
    TranslationProviderFactory,
)
from translate_pdf.translate.translate import run_translate_step

app_config = load_app_config()
run_path = generate_run_path(app_config.output_directory)
configure_logging(run_path / RUN_LOG_FILE_NAME)
app_config_summary = summarize_app_config(app_config)
write_initial_run_metadata(run_path, app_config_summary)

file_context = FileContext.from_name(
    app_config.document_name,
    input_file_path=(
        app_config.input_directory / f"{app_config.document_name}.pdf"
    ),
    output_path=app_config.output_directory,
)

ocr_provider = OcrProviderFactory.create(
    app_config.ocr_provider,
    app_config.ocr.llm_ocr,
)
ocr_result = run_ocr2pdf_step(
    file_context,
    app_config.ocr,
    ocr_provider,
    no_cache=app_config.no_cache,
    write_artifacts=app_config.write_artifacts,
    run_path=run_path,
    app_config_summary=app_config_summary,
)

translation_provider = TranslationProviderFactory.create(
    app_config.translation_provider,
    app_config.translation,
)
translation_result = run_translate_step(
    ocr_result.run_id,
    app_config.source_language or app_config.ocr.ocr_language.value,
    app_config.target_language,
    provider=translation_provider,
    no_cache=app_config.no_cache,
    write_artifacts=app_config.write_artifacts,
)

translated_pdf = run_text2pdf_step(
    ocr_result.run_id,
    app_config.text2pdf,
    app_config.translation,
    document_type=DocumentType.MANGA,
    layout_config=app_config.ocr.llm_ocr,
    write_artifacts=app_config.write_artifacts,
)
print(f"Translated PDF: {translated_pdf}")
```

`load_app_config()` reads `app-config.yml` from the current directory and loads a neighboring `.env` file. Pass a `Path` to load a config from another location. `FileContext` points the run at the input PDF and output directory.

The OCR step creates the run and returns its ID. Pass that ID to the translation and rendering steps so they use the same persisted results. The rendered PDF path is returned by `run_text2pdf_step`.

The sample omits exception handling and result-status checks. See [Errors to catch](./errors.md) before using it in an application that needs to recover from provider, database, or document errors. The `translate-pdf` command also performs a completed-PDF cache check before starting the steps.
