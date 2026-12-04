from types import FunctionType

import pytest

from translate_pdf.shared.config.utils.app_config import _read_nonempty_string
from translate_pdf.text2pdf.model.page_layout_validation_error import (
    PageLayoutValidationError,
)
from translate_pdf.text2pdf.model.text2pdf_error import Text2PdfError
from translate_pdf.text2pdf.utils.error_details import describe_text2pdf_error


class ErrorWithDetails(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        pgcode: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.pgcode = pgcode


def test_text2pdf_error_details_context_and_reuse() -> None:
    minimal = Text2PdfError(
        "safe reason", phase="render", error_type="ValueError", page=None, model=None, stack=()
    )
    assert str(minimal) == "phase: render error_type: ValueError reason: safe reason"
    assert minimal.details["stack"] == []
    full = Text2PdfError(
        "failed", phase="layout", error_type="RuntimeError", page=2, model="model", stack=("module.function:1",)
    )
    assert "page: 2" in str(full)
    assert "model: model" in str(full)
    assert "location: module.function:1" in str(full)
    assert describe_text2pdf_error(full, phase="other") is full


def test_error_description_selects_safe_reason_sources() -> None:
    safe_layout = describe_text2pdf_error(
        PageLayoutValidationError("controlled layout error"), phase="layout", page=3
    )
    assert safe_layout.reason == "controlled layout error"

    try:
        _read_nonempty_string(" ", "config.name")
    except ValueError as error:
        config_error = error
    else:
        raise AssertionError("expected config validation error")
    described = describe_text2pdf_error(config_error, phase="config")
    assert described.reason == "config.name must be a non-empty string"
    assert described.stack

    os_error = describe_text2pdf_error(OSError(13, "sensitive path"), phase="read")
    assert "errno: 13" in os_error.reason
    status_error = ErrorWithDetails("provider payload", status_code=503)
    assert "HTTP 503" in describe_text2pdf_error(status_error, phase="llm").reason
    sql_error = ErrorWithDetails("database detail", pgcode="23505")
    assert "SQLSTATE 23505" in describe_text2pdf_error(sql_error, phase="database").reason
    sql_error = ErrorWithDetails("database detail", pgcode="bad")
    assert "Unexpected failure" in describe_text2pdf_error(sql_error, phase="database").reason


def test_error_description_recognizes_litellm_provider_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    module_name = "litellm.litellm_core_utils.get_llm_provider_logic"
    def raise_provider_error() -> None:
        raise RuntimeError("private request body")

    provider_error = FunctionType(
        raise_provider_error.__code__, {"__name__": module_name}, "raise_provider_error"
    )
    try:
        provider_error()
    except RuntimeError as error:
        described = describe_text2pdf_error(error, phase="llm")
    else:
        raise AssertionError("expected provider error")
    assert "check the provider prefix" in described.reason
    assert "private request body" not in str(described)
