import json
import re
from collections.abc import Mapping, Sequence

from ..model.translation_request_context import TranslationRequestContext
from ..model.translation_request_error import TranslationRequestError


def format_translation_request_error(
    error: Exception,
    context: TranslationRequestContext,
) -> TranslationRequestError:
    details = _request_details(error, context)
    message = getattr(error, "message", None)
    if not isinstance(message, str):
        message = str(error)
    safe_message = _redact_source_text(message, context.source_texts)
    if safe_message:
        details.append(f"provider_message={_limit(safe_message, 500)}")
    return TranslationRequestError("Translation request failed " + " ".join(details))


def _request_details(
    error: Exception,
    context: TranslationRequestContext,
) -> list[str]:
    details = [
        f"page={context.page_number}",
        f"batch={context.batch_number}/{context.total_batches}",
        f"request={context.request_number}",
        f"split_path={context.split_path}",
        f"spans={context.span_count}",
        f"estimated_input_tokens={context.estimated_input_tokens}",
        f"estimated_output_tokens={context.estimated_output_tokens}",
        f"elapsed_seconds={context.elapsed_seconds:.3f}",
        f"provider={context.provider_name}",
        f"model={context.model}",
        f"error_type={type(error).__name__}",
        f"reason={context.reason}",
    ]
    details.extend(_provider_error_details(error))
    return details


def _provider_error_details(error: Exception) -> list[str]:
    details: list[str] = []
    status_code = _string_value(getattr(error, "status_code", None))
    llm_provider = _string_value(getattr(error, "llm_provider", None))
    request_id = _string_value(getattr(error, "request_id", None)) or _response_header(
        error, ("x-request-id", "request-id", "x-litellm-call-id")
    )
    retry_after = _response_header(error, ("retry-after",))
    _append_detail(details, "status_code", status_code)
    _append_detail(
        details,
        "provider_error_type",
        _string_value(getattr(error, "type", None)),
        max_length=100,
    )
    _append_detail(
        details,
        "provider_error_code",
        _string_value(getattr(error, "code", None)),
        max_length=100,
    )
    _append_detail(
        details, "provider_retries", _string_value(getattr(error, "num_retries", None))
    )
    _append_detail(details, "llm_provider", llm_provider, max_length=100)
    _append_detail(details, "request_id", request_id, max_length=128)
    _append_detail(details, "retry_after", retry_after, max_length=32)
    return details


def _append_detail(
    details: list[str],
    name: str,
    value: str | None,
    *,
    max_length: int | None = None,
) -> None:
    if value is None:
        return
    if max_length is not None:
        value = _limit(value, max_length)
    details.append(f"{name}={value}")


def _response_header(error: Exception, names: Sequence[str]) -> str | None:
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if not isinstance(headers, Mapping):
        return None
    for name in names:
        value = headers.get(name)
        if isinstance(value, str):
            return value
    return None


def _redact_source_text(message: str, source_texts: Sequence[str]) -> str:
    safe_message = " ".join(message.split())
    candidates: set[str] = set()
    for source_text in source_texts:
        candidates.update(_source_text_variants(source_text))
    for candidate in sorted(candidates, key=len, reverse=True):
        safe_message = _redact_source_variant(safe_message, candidate)
    return safe_message


def _source_text_variants(source_text: str) -> set[str]:
    if not source_text:
        return set()
    normalized = " ".join(source_text.split())
    escaped = json.dumps(source_text, ensure_ascii=True)[1:-1]
    return {
        variant
        for variant in {source_text, normalized, escaped}
        if variant and _is_sensitive_source_variant(variant)
    }


def _is_sensitive_source_variant(variant: str) -> bool:
    return len(variant.strip()) >= 8 or any(character.isalnum() for character in variant)


def _redact_source_variant(message: str, candidate: str) -> str:
    pattern = re.escape(candidate)
    if len(candidate.strip()) < 8:
        pattern = rf"(?<!\w){pattern}(?!\w)"
    return re.sub(pattern, "[document text]", message, flags=re.IGNORECASE)


def _string_value(value: object) -> str | None:
    if isinstance(value, str) and value:
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _limit(value: str, max_length: int) -> str:
    if len(value) <= max_length:
        return value
    return value[: max_length - 3] + "..."
