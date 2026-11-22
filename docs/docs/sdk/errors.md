---
title: SDK Errors
sidebar_position: 2
---

# Errors to catch

The SDK step functions raise exceptions to the caller. The `translate-pdf` command catches failures and returns exit code `1`; calling the steps directly does not provide that CLI error handling.

### Application exceptions

Import these exceptions from their model modules:

```python
from translate_pdf.ocr2pdf.model.llm_ocr_response_error import LlmOcrResponseError
from translate_pdf.shared.config.model.app_config_error import AppConfigError
from translate_pdf.shared.pdf.model.pdf_validation_error import PdfValidationError
from translate_pdf.text2pdf.model.text2pdf_error import Text2PdfError
from translate_pdf.translate.model.translation_request_error import (
    TranslationRequestError,
)
```

| Exception | Where it occurs | Meaning and handling |
| --- | --- | --- |
| `AppConfigError` (`ValueError`) | `load_app_config()` | The config cannot be read, contains invalid YAML, or has unsupported keys, types, or values. Correct the config before retrying. A missing config file uses defaults instead of raising this error. |
| `PdfValidationError` (`ValueError`) | `run_ocr2pdf_step()` and final-PDF cache preparation | The input fails PDF validation, for example because it is empty, damaged, password-protected, or has an invalid signature. Supply a valid, unencrypted PDF. File access errors can also raise `OSError`. |
| `LlmOcrResponseError` (`ValueError`) | `run_ocr2pdf_step()` with LLM OCR | The model response is unusable and internal recovery did not succeed or was not allowed. Its `retryable` and `fallbackable` attributes describe response recovery; they do not guarantee that repeating the whole step will succeed. |
| `TranslationRequestError` (`RuntimeError`) | `run_translate_step()` | A translation request failed, returned an unrecoverable response, or could not be split into smaller batches. The message contains diagnostic request context such as page, batch, provider, model, and failure reason. Inspect that context and correct provider settings or request limits before retrying. |
| `Text2PdfError` (`RuntimeError`) | `run_text2pdf_step()` | A failure while loading run data, rendering, reporting, or invoking `on_rendered_pdf` is wrapped with rendering context. Inspect its fields to identify the failing operation. |

Catch these subclasses before a general `ValueError` or `RuntimeError` handler if they need different recovery behavior.

### Database, file, and validation errors

OCR and translation can also propagate exceptions without wrapping them in an application exception:

| Exception | Meaning and handling |
| --- | --- |
| `psycopg2.OperationalError` | A database connection or operation failed. Connection establishment already retries up to four attempts, with a one-second delay between attempts. Check connectivity and database credentials before retrying. Catch this before `psycopg2.Error`. |
| `psycopg2.Error` | Another PostgreSQL failure, such as a query or constraint error. Inspect the exception type and SQLSTATE rather than assuming a retry will fix it. |
| `OSError` | An input, output, log, or export file could not be accessed. This includes `FileNotFoundError` and `PermissionError`. Check paths and permissions. |
| `TypeError` or `ValueError` | Invalid arguments, provider configuration, or persisted metadata. Examples include an unknown `run_id`, missing OCR step results, an unregistered target language, or token limits that leave no room for input. |
| `RuntimeError` | Missing or invalid database environment settings, incomplete OCR results, or missing persisted page records. Check setup and prerequisites before continuing. |

Other provider exceptions can propagate from OCR, so these tables are not an exhaustive list of third-party exceptions. In the rendering step, failures inside its processing block, including database and file errors, are surfaced as `Text2PdfError` instead.

### Inspect rendering failures

`Text2PdfError` exposes `phase`, `error_type`, `page`, `model`, `reason`, and `stack`. The page and model can be `None`. Its `details` property returns the same context as a dictionary, and `__cause__` retains the underlying exception. Catch the wrapper even when the underlying failure is a database or provider error.

For example, replace the rendering call in the workflow above with:

```python
import logging

from translate_pdf.text2pdf.model.text2pdf_error import Text2PdfError

logger = logging.getLogger(__name__)

try:
    translated_pdf = run_text2pdf_step(
        ocr_result.run_id,
        app_config.text2pdf,
        app_config.translation,
        document_type=DocumentType.MANGA,
        layout_config=app_config.ocr.llm_ocr,
        write_artifacts=app_config.write_artifacts,
    )
except Text2PdfError as error:
    logger.error(
        "PDF rendering failed phase: %s page: %s model: %s error_type: %s reason: %s",
        error.phase,
        error.page,
        error.model,
        error.error_type,
        error.reason,
    )
    raise
```

The wrapper describes the failure without document contents or provider payloads. Avoid logging raw provider exceptions or `__cause__`, which can contain document text or credentials.

### Failure reports and internal recovery

OCR and translation attempt to persist failure reports in PostgreSQL and then re-raise the exception. A failure can occur before a run or step report exists, and a reporting failure can interrupt those handlers. Rendering attempts to report the failure while preserving the original `Text2PdfError` if reporting also fails. When artifact writing is enabled, run metadata is also exported to `run.json`; use PostgreSQL as the source of truth for reusable processing data.

For returned OCR and translation metadata, check `success` before continuing and use `status` and `error_list` for diagnostics. A failed call normally raises instead of returning failed metadata, so result checks do not replace exception handling.

Some caught errors are handled internally:

- LLM OCR retries retryable invalid responses and can fall back to RapidOCR after response validation attempts are exhausted. Non-retryable responses and provider request failures do not use that response fallback.
- Translation handles `TranslationResponseError` from the provider by retaining valid partial translations and retrying missing spans, or by splitting retryable batches. An unrecoverable request failure is exposed as `TranslationRequestError`. Calling a provider's `translate_batch()` directly can raise `TranslationResponseError` instead.
- Rendering can recover from layout validation or lettering-fit failures using its fallback logic. Unrecovered processing failures reach SDK callers as `Text2PdfError`; inspect `error_type` for the underlying type, such as `PageLayoutValidationError` or `LetteringFitError`.
