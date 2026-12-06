from types import SimpleNamespace

from translate_pdf.translate.model.translation_request_context import (
    TranslationRequestContext,
)
from translate_pdf.translate.utils.error_details import (
    _limit,
    _redact_source_text,
    _response_header,
    _string_value,
    format_translation_request_error,
)


def test_translation_error_details_redact_document_text_and_bound_fields() -> None:
    class ProviderError(Exception):
        message = 'failed: confidential phrase and "tiny"'
        status_code = 503
        llm_provider = "provider" * 20
        request_id = "request" * 30
        retry_after = "retry-after"
        type = "provider type" * 20
        code = "provider code" * 20
        num_retries = 3

        def __init__(self) -> None:
            super().__init__("exception message")
            self.response = SimpleNamespace(
                headers={"x-request-id": "header-request", "retry-after": "4"}
            )

    error = format_translation_request_error(
        ProviderError(),
        TranslationRequestContext(
            page_number=2,
            batch_number=1,
            total_batches=3,
            request_number=2,
            split_path="L",
            span_count=2,
            estimated_input_tokens=100,
            estimated_output_tokens=200,
            elapsed_seconds=1.25,
            provider_name="litellm",
            model="model",
            reason="failed",
            source_texts=("confidential phrase", "tiny", ""),
        ),
    )
    message = str(error)
    assert "page=2" in message
    assert "batch=1/3" in message
    assert "status_code=503" in message
    assert "provider_retries=3" in message
    assert "request_id=request" in message
    assert "retry_after=4" in message
    assert "[document text]" in message
    assert "confidential phrase" not in message
    assert "tiny" not in message
    assert "provider type" * 10 not in message
    assert "provider code" * 10 not in message


def test_translation_error_helpers_cover_header_and_type_fallbacks() -> None:
    assert _response_header(RuntimeError("x"), ("request-id",)) is None
    assert _response_header(
        SimpleNamespace(response=SimpleNamespace(headers={"x": 2})), ("x",)
    ) is None
    assert _response_header(
        SimpleNamespace(response=SimpleNamespace(headers={"x": "value"})), ("missing", "x")
    ) == "value"
    assert _redact_source_text("  hello\nworld  ", ["hello world"]) == "[document text]"
    assert _redact_source_text("a tiny x", ["tiny"]) == "a [document text] x"
    assert _string_value("value") == "value"
    assert _string_value(10) == "10"
    assert _string_value(True) is None
    assert _string_value(1.2) is None
    assert _limit("short", 5) == "short"
    assert _limit("a long string", 8) == "a lon..."


def test_translation_error_details_cover_empty_and_punctuation_only_messages() -> None:
    def format_error(message: str, source_texts: list[str]) -> str:
        return str(
            format_translation_request_error(
                RuntimeError(message),
                TranslationRequestContext(
                    page_number=1,
                    batch_number=1,
                    total_batches=1,
                    request_number=1,
                    split_path="",
                    span_count=0,
                    estimated_input_tokens=0,
                    estimated_output_tokens=0,
                    elapsed_seconds=0,
                    provider_name="provider",
                    model="model",
                    reason="failure",
                    source_texts=tuple(source_texts),
                ),
            )
        )

    assert "provider_message=" not in format_error("", [])
    assert "!!!" in format_error("!!!", ["   ", "!!!"])
