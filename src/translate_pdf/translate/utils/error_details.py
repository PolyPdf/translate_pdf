import json
import re
from collections.abc import Mapping, Sequence

from ..model.translation_request_error import TranslationRequestError


def format_translation_request_error(
    error: Exception,
    *,
    page_number: int,
    batch_number: int,
    total_batches: int,
    request_number: int,
    split_path: str,
    span_count: int,
    estimated_input_tokens: int,
    estimated_output_tokens: int,
    elapsed_seconds: float,
    provider_name: str,
    model: str,
    reason: str,
    source_texts: Sequence[str],
) -> TranslationRequestError:
    details = [
        f"page={page_number}",
        f"batch={batch_number}/{total_batches}",
        f"request={request_number}",
        f"split_path={split_path}",
        f"spans={span_count}",
        f"estimated_input_tokens={estimated_input_tokens}",
        f"estimated_output_tokens={estimated_output_tokens}",
        f"elapsed_seconds={elapsed_seconds:.3f}",
        f"provider={provider_name}",
        f"model={model}",
        f"error_type={type(error).__name__}",
        f"reason={reason}",
    ]
    status_code = _string_value(getattr(error, "status_code", None))
    llm_provider = _string_value(getattr(error, "llm_provider", None))
    request_id = _string_value(getattr(error, "request_id", None)) or _response_header(
        error, ("x-request-id", "request-id", "x-litellm-call-id")
    )
    retry_after = _response_header(error, ("retry-after",))
    if status_code is not None:
        details.append(f"status_code={status_code}")
    provider_error_type = _string_value(getattr(error, "type", None))
    if provider_error_type is not None:
        details.append(f"provider_error_type={_limit(provider_error_type, 100)}")
    provider_error_code = _string_value(getattr(error, "code", None))
    if provider_error_code is not None:
        details.append(f"provider_error_code={_limit(provider_error_code, 100)}")
    retries = _string_value(getattr(error, "num_retries", None))
    if retries is not None:
        details.append(f"provider_retries={retries}")
    if llm_provider is not None:
        details.append(f"llm_provider={_limit(llm_provider, 100)}")
    if request_id is not None:
        details.append(f"request_id={_limit(request_id, 128)}")
    if retry_after is not None:
        details.append(f"retry_after={_limit(retry_after, 32)}")

    message = getattr(error, "message", None)
    if not isinstance(message, str):
        message = str(error)
    safe_message = _redact_source_text(message, source_texts)
    if safe_message:
        details.append(f"provider_message={_limit(safe_message, 500)}")
    return TranslationRequestError("Translation request failed " + " ".join(details))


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
        if not source_text:
            continue
        variants = {source_text}
        normalized = " ".join(source_text.split())
        if normalized:
            variants.add(normalized)
        escaped = json.dumps(source_text, ensure_ascii=True)[1:-1]
        if escaped:
            variants.add(escaped)
        for variant in variants:
            if len(variant.strip()) >= 8 or any(
                character.isalnum() for character in variant
            ):
                candidates.add(variant)
    for candidate in sorted(candidates, key=len, reverse=True):
        pattern = re.escape(candidate)
        if len(candidate.strip()) < 8:
            pattern = rf"(?<!\w){pattern}(?!\w)"
        safe_message = re.sub(
            pattern, "[document text]", safe_message, flags=re.IGNORECASE
        )
    return safe_message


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
