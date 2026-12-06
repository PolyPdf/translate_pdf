from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Self

import pytest

from translate_pdf.ocr2pdf.model.llm_ocr_config import LlmOcrConfig
from translate_pdf.ocr2pdf.model.llm_ocr_response_error import LlmOcrResponseError
from translate_pdf.ocr2pdf.model.metadata import BoundingBox, TextMetadata
from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.ocr2pdf.model.ocr_result import OcrResult
from translate_pdf.ocr2pdf.providers.llm_ocr import llm_ocr_provider as llm_module
from translate_pdf.ocr2pdf.providers.llm_ocr.llm_ocr_provider import (
    LLM_OCR_MAX_RESPONSE_ATTEMPTS,
    LlmOcrProvider,
    _build_page_text,
    _parse_image_response,
)


class FakePage:
    number = 1
    rect = SimpleNamespace(x0=5, y0=7, width=100, height=200)


class FakeDocument:
    def __init__(self, pages: Sequence[FakePage]) -> None:
        self.pages = list(pages)
        self.page_count = len(pages)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def load_page(self, index: int) -> FakePage:
        return self.pages[index]


def _span(text: str = "recognized") -> TextMetadata:
    return TextMetadata(text, "Serif", "12px", BoundingBox(5, 7, 10, 4))


def _response(content: object, finish_reason: str = "stop") -> SimpleNamespace:
    choice = SimpleNamespace(
        message=SimpleNamespace(content=content),
        finish_reason=finish_reason,
    )
    return SimpleNamespace(choices=[choice])


def _valid_response() -> SimpleNamespace:
    return _response(
        '{"spans":[{"text":"ok","fontFamily":"serif","fontSize":12,'
        '"boundingBox":{"x":0,"y":0,"width":10,"height":10}}]}'
    )


def test_page_count_iteration_and_requested_page_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = [FakePage(), FakePage()]
    pages[1].number = 1
    document = FakeDocument(pages)
    monkeypatch.setattr(llm_module.pymupdf, "open", lambda _: document)
    provider = LlmOcrProvider(LlmOcrConfig())
    monkeypatch.setattr(provider, "_extract_page", lambda page, number, _: OcrResult(number, str(number), [], True))

    assert provider.name == "llm_ocr"
    assert provider.get_page_count(Path("input.pdf")) == 2
    input_path = Path("input.pdf")
    ocr_config = OCRConfig()
    assert [item.page_number for item in provider.extract_pages(input_path, ocr_config)] == [1, 2]
    assert [item.page_number for item in provider.extract_pages_for_numbers(input_path, ocr_config, [2])] == [2]
    invalid_pages = provider.extract_pages(input_path, ocr_config, [0])
    with pytest.raises(ValueError, match="outside the PDF"):
        list(invalid_pages)


def test_page_image_rendering_builds_absolute_page_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm_module, "render_llm_page_image", lambda *args, **kwargs: "data:image/png;base64,x")
    monkeypatch.setattr(llm_module.pymupdf, "set_messages", lambda **_: None)

    url, bounds = LlmOcrProvider._render_page_image(FakePage(), OCRConfig(), "model")

    assert url.startswith("data:image/png")
    assert bounds == BoundingBox(5, 7, 100, 200)


def test_read_image_retries_validation_then_parses_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = LlmOcrProvider(LlmOcrConfig())
    answers = iter([_response("not json"), _valid_response()])
    calls: list[str] = []
    monkeypatch.setattr(
        provider,
        "_request_image",
        lambda image, language, bounds, correction: calls.append(correction)
        or next(answers),
    )

    result = provider._read_image("image", "jpn", BoundingBox(1, 2, 50, 80), 4)

    assert result[0].text == "ok"
    assert calls == ["", calls[1]]
    assert calls[1].startswith("\nCorrect this validation issue:")


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (SimpleNamespace(choices=[]), "no choices"),
        (_response("{}", "length"), "output token limit"),
        (_response("{}", "max_tokens"), "output token limit"),
        (_response("{}", "content_filter"), "filtered"),
        (_response(None), "no final answer"),
        (_response("  "), "no final answer"),
        (_response("not json"), "invalid JSON"),
    ],
)
def test_image_response_rejects_invalid_model_outputs(
    response: SimpleNamespace, reason: str
) -> None:
    page_bounds = BoundingBox(0, 0, 100, 100)
    with pytest.raises(LlmOcrResponseError, match=reason):
        _parse_image_response(response, page_bounds)


def test_image_response_parsing_maps_schema_errors_and_success() -> None:
    page_bounds = BoundingBox(3, 4, 200, 400)
    result = _parse_image_response(_valid_response(), page_bounds)
    assert result[0].text == "ok"
    assert result[0].bounding_box == BoundingBox(3, 4, 2, 4)

    malformed_spans_response = _response("{\"spans\":\"wrong\"}")
    with pytest.raises(LlmOcrResponseError, match="spans"):
        _parse_image_response(malformed_spans_response, page_bounds)

    non_string = _response(5)
    with pytest.raises(LlmOcrResponseError, match="no final answer"):
        _parse_image_response(non_string, page_bounds)


def test_terminal_validation_error_reports_retry_and_fallback_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = LlmOcrProvider(LlmOcrConfig())
    monkeypatch.setattr(provider, "_request_image", lambda *args: _response("not json"))

    image_bounds = BoundingBox(0, 0, 10, 10)
    with pytest.raises(LlmOcrResponseError) as error:
        provider._read_image("image", "jpn", image_bounds, 7)

    assert not error.value.retryable
    assert error.value.fallbackable
    assert f"attempt: {LLM_OCR_MAX_RESPONSE_ATTEMPTS}/{LLM_OCR_MAX_RESPONSE_ATTEMPTS}" in str(error.value)

    monkeypatch.setattr(
        provider,
        "_request_image",
        lambda *args: _response("{}", "length"),
    )
    image_bounds = BoundingBox(0, 0, 10, 10)
    with pytest.raises(LlmOcrResponseError) as non_retryable:
        provider._read_image("image", "jpn", image_bounds, 7)
    assert not non_retryable.value.retryable
    assert not non_retryable.value.fallbackable


def test_zero_response_attempt_limit_raises_exhausted_runtime_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = LlmOcrProvider(LlmOcrConfig())
    monkeypatch.setattr(llm_module, "LLM_OCR_MAX_RESPONSE_ATTEMPTS", 0)
    image_bounds = BoundingBox(0, 0, 10, 10)

    with pytest.raises(RuntimeError, match="attempts exhausted"):
        provider._read_image("image", "jpn", image_bounds, 1)


def test_extract_page_success_and_non_fallbackable_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = LlmOcrProvider(LlmOcrConfig())
    monkeypatch.setattr(provider, "_render_page_image", lambda *args: ("image", BoundingBox(0, 0, 10, 10)))
    monkeypatch.setattr(provider, "_read_image", lambda *args: [_span(), _span("second")])
    page = FakePage()
    ocr_config = OCRConfig()

    result = provider._extract_page(page, 2, ocr_config)
    assert result.text == "recognized\nsecond\n"
    assert result.ocr_attempted

    error = LlmOcrResponseError("cannot retry", retryable=False)
    monkeypatch.setattr(provider, "_read_image", lambda *args: (_ for _ in ()).throw(error))
    page = FakePage()
    ocr_config = OCRConfig()
    with pytest.raises(LlmOcrResponseError) as raised:
        provider._extract_page(page, 2, ocr_config)
    assert raised.value is error


@pytest.mark.parametrize("fallback_result", [OcrResult(2, "fallback", [_span()], True), OcrResult(2, "fallback", [_span()], False, True)])
def test_extract_page_returns_rapidocr_fallback(
    monkeypatch: pytest.MonkeyPatch, fallback_result: OcrResult
) -> None:
    provider = LlmOcrProvider(LlmOcrConfig())
    monkeypatch.setattr(provider, "_render_page_image", lambda *args: ("image", BoundingBox(0, 0, 10, 10)))
    monkeypatch.setattr(
        provider,
        "_read_image",
        lambda *args: (_ for _ in ()).throw(
            LlmOcrResponseError("bad response", fallbackable=True)
        ),
    )
    monkeypatch.setattr(
        llm_module.RapidOCRProvider,
        "extract_page",
        lambda *args: fallback_result,
    )

    result = provider._extract_page(FakePage(), 2, OCRConfig())

    assert result.text == "fallback"
    assert result.metadata == fallback_result.metadata
    assert result.native_fallback == fallback_result.native_fallback


@pytest.mark.parametrize(
    ("fallback", "expected"),
    [
        (RuntimeError("fallback crashed"), "fallback failed error_type: RuntimeError"),
        (OcrResult(2, "", [], True), "fallback returned no text"),
    ],
)
def test_rapidocr_fallback_failure_becomes_non_retryable_error(
    monkeypatch: pytest.MonkeyPatch,
    fallback: Exception | OcrResult,
    expected: str,
) -> None:
    provider = LlmOcrProvider(LlmOcrConfig())
    monkeypatch.setattr(provider, "_render_page_image", lambda *args: ("image", BoundingBox(0, 0, 10, 10)))
    monkeypatch.setattr(
        provider,
        "_read_image",
        lambda *args: (_ for _ in ()).throw(
            LlmOcrResponseError("bad response", fallbackable=True)
        ),
    )

    def fallback_page(*args: object) -> OcrResult:
        if isinstance(fallback, Exception):
            raise fallback
        return fallback

    monkeypatch.setattr(llm_module.RapidOCRProvider, "extract_page", fallback_page)
    page = FakePage()
    ocr_config = OCRConfig()
    with pytest.raises(LlmOcrResponseError, match=expected) as error:
        provider._extract_page(page, 2, ocr_config)
    assert not error.value.retryable


def test_page_text_joins_spans_and_empty_metadata() -> None:
    assert _build_page_text([]) == ""
    assert _build_page_text([_span("one"), _span("two")]) == "one\ntwo\n"


def test_image_request_contains_page_prompt_schema_and_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = LlmOcrProvider(LlmOcrConfig(model="model-x"))
    response = _valid_response()
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        llm_module,
        "complete",
        lambda config, messages, **kwargs: calls.append(
            {"config": config, "messages": messages, **kwargs}
        )
        or response,
    )

    assert provider._request_image(
        "data:image/png;base64,abc", "jpn", BoundingBox(0, 0, 100, 200), "please fix"
    ) is response

    request = calls[0]
    assert request["config"] is provider._config
    messages = request["messages"]
    assert isinstance(messages, list)
    user_message = messages[1]
    assert isinstance(user_message, dict)
    content = user_message["content"]
    assert isinstance(content, list)
    assert content[0]["text"].endswith("please fix")
    assert content[1]["image_url"]["url"] == "data:image/png;base64,abc"
    assert request["response_format"]["type"] == "json_schema"
    assert request["disable_thinking"] is True
