from types import SimpleNamespace

import pytest

from translate_pdf.ocr2pdf.model.llm_ocr_response_error import LlmOcrResponseError
from translate_pdf.ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.ocr2pdf.model.ocr_dpi import OCRDpi
from translate_pdf.ocr2pdf.model.ocr_language import OCRLanguage
from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.shared.litellm.utils import api_key, token_usage
from translate_pdf.shared.litellm.utils.payload import compact_json
from translate_pdf.text2pdf.model.text2pdf_config import Text2PdfConfig
from translate_pdf.translate.model.constant import CONTEXT_SAFETY_TOKENS
from translate_pdf.translate.model.translation_response_error import (
    TranslationResponseError,
)
from translate_pdf.translate.utils import batching, echo, retry


def test_configuration_models_validate_options_and_derive_settings() -> None:
    assert LlmConfig("ollama_chat/model").resolved_api_base
    assert LlmConfig("deepseek/model").resolved_api_base
    assert LlmConfig("openai/model").resolved_api_base is None
    assert (
        LlmConfig("model", api_base="https://api.example.com/v1").resolved_api_base
        == "https://api.example.com/v1"
    )
    assert LlmConfig("model", api_key="secret").public_settings["model"] == "model"
    for kwargs in (
        {"model": " "},
        {"model": "m", "api_base": " "},
        {"model": "m", "api_key": " "},
        {"model": "m", "context_window_tokens": True},
        {"model": "m", "context_window_tokens": 0},
        {"model": "m", "max_output_tokens": 0},
        {"model": "m", "context_window_tokens": 10, "max_output_tokens": 10},
    ):
        with pytest.raises(ValueError):
            LlmConfig(**kwargs)
    defaults = OCRConfig()
    assert defaults.ocr_language is OCRLanguage.JAPANESE
    assert defaults.ocr_dpi is OCRDpi.MEDIUM
    for kwargs, error in (
        ({"ocr_language": "eng"}, TypeError),
        ({"ocr_dpi": 300}, TypeError),
        ({"llm_ocr": None}, TypeError),
        ({"max_workers": True}, TypeError),
        ({"max_workers": 0}, ValueError),
        ({"minimum_extracted_text_length": True}, ValueError),
        ({"minimum_extracted_text_length": -1}, ValueError),
        ({"minimum_drawing_count_for_ocr": True}, ValueError),
        ({"minimum_drawing_count_for_ocr": -1}, ValueError),
        ({"minimum_image_coverage_for_ocr": True}, ValueError),
        ({"minimum_image_coverage_for_ocr": 1.1}, ValueError),
    ):
        with pytest.raises(error):
            OCRConfig(**kwargs)

    for kwargs, error in (
        ({"llm": object()}, TypeError),
        ({"layout": object()}, TypeError),
        ({"font_selection": object()}, TypeError),
        ({"preserve_style": 1}, TypeError),
        ({"background_color": "black"}, ValueError),
        ({"text_color": "#12345g"}, ValueError),
        ({"background_opacity": True}, ValueError),
        ({"background_opacity": float("nan")}, ValueError),
        ({"background_opacity": 1.1}, ValueError),
        ({"font_family": " "}, ValueError),
        ({"font_size": True}, ValueError),
        ({"font_size": 0}, ValueError),
        ({"font_selection_model": " "}, ValueError),
        ({"font_selection_api_base": " "}, ValueError),
        ({"fonts_directory": "fonts"}, TypeError),
        ({"box_padding_rem": True}, ValueError),
        ({"box_padding_rem": -1}, ValueError),
    ):
        with pytest.raises(error):
            Text2PdfConfig(**kwargs)
    assert Text2PdfConfig(background_opacity=0, box_padding_rem=0)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://localhost:11434/v1",
        "http://127.0.0.1:8000/v1",
        "http://10.0.0.5:8000/v1",
        "http://ollama:11434/v1",
        "http://ollama.local:11434/v1",
        "https://api.example.com/v1",
    ],
)
def test_llm_api_base_allows_tls_and_private_self_hosted_urls(endpoint: str) -> None:
    assert LlmConfig("model", api_base=endpoint).resolved_api_base == endpoint


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://api.example.com/v1",
        "ftp://ollama.local/v1",
        "https://user:password@api.example.com/v1",
        "http://[2001:4860:4860::8888]:8000/v1",
        "https://api.example.com:99999/v1",
    ],
)
def test_llm_api_base_rejects_insecure_or_invalid_urls(endpoint: str) -> None:
    with pytest.raises(ValueError, match="api_base"):
        LlmConfig("model", api_base=endpoint)


def test_api_key_resolution() -> None:
    assert api_key.resolve_api_key(None, "llm.api_key") is None
    assert api_key.resolve_api_key(" value ", "llm.api_key") == "value"
    with pytest.raises(ValueError):
        api_key.resolve_api_key("${TEST_KEY}", "llm.api_key")


def test_api_key_environment_references(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_TRANSLATE_PDF_KEY", "  resolved  ")
    assert api_key.resolve_api_key("${TEST_TRANSLATE_PDF_KEY}", "llm.api_key") == "resolved"
    monkeypatch.setenv("TEST_TRANSLATE_PDF_KEY", " ")
    with pytest.raises(ValueError):
        api_key.resolve_api_key("${TEST_TRANSLATE_PDF_KEY}", "llm.api_key")
    monkeypatch.delenv("TEST_TRANSLATE_PDF_KEY")
    with pytest.raises(ValueError):
        api_key.resolve_api_key("${TEST_TRANSLATE_PDF_KEY}", "llm.api_key")
    for value in (1, " ", "${KEY", "prefix-${KEY}"):
        with pytest.raises(ValueError):
            api_key.resolve_api_key(value, "llm.api_key")


def test_retry_and_echo_classification() -> None:
    class ContextWindowError(Exception):
        pass

    class ProviderError(Exception):
        message = "payload too large"

    class StatusError(Exception):
        status_code = 413

    assert retry.is_context_window_error(ContextWindowError())
    assert retry.is_context_window_error(ProviderError())
    assert retry.is_context_window_error(StatusError())
    assert not retry.is_context_window_error(RuntimeError("other"))
    assert retry.is_output_repetition_error(RuntimeError("token repeat limit reached"))
    assert retry.is_output_repetition_error(ProviderError()) is False
    assert echo.find_unchanged_text_ids(
        {0: "  Café  ", 1: "https://example.test/a", 2: "abc_def", 3: "123", 4: ""},
        {0: "café", 1: "https://example.test/a", 2: "abc_def", 3: "123", 4: ""},
        "en",
        "fr",
    ) == {0}
    assert echo.find_unchanged_text_ids({1: "same"}, {1: "same"}, "EN", "en") == set()


def test_token_usage_parsing_collection_and_context() -> None:
    empty = token_usage.empty_token_usage()
    assert token_usage.parse_token_usage(None) == empty
    assert token_usage.parse_token_usage({"promptTokens": 3})["promptTokens"] == 3
    assert token_usage.merge_token_usage(empty, empty) == empty
    for value in ([], {"calls": True}, {"calls": -1}, {"calls": 1.2}):
        with pytest.raises(TypeError):
            token_usage.parse_token_usage(value)

    collector = token_usage.TokenUsageCollector()
    collector.record_response(None)
    collector.record_response(SimpleNamespace(prompt_tokens=2, completion_tokens=3, total_tokens=None))
    collector.record_response(SimpleNamespace(prompt_tokens=None, completion_tokens=None, total_tokens=None))
    assert collector.snapshot() == {
        "promptTokens": 2,
        "completionTokens": 3,
        "totalTokens": 5,
        "calls": 3,
        "reportedCalls": 1,
    }
    token_usage.record_completion_usage(None)
    with token_usage.track_token_usage(collector) as active:
        token_usage.record_completion_usage(
            SimpleNamespace(prompt_tokens=1, completion_tokens=0, total_tokens=1)
        )
        assert active is collector
    assert collector.snapshot()["calls"] == 4


def test_translation_batch_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(batching, "count_tokens", lambda *, model, text: len(text))
    monkeypatch.setattr(batching, "schema_instruction", lambda model, response_format: "")
    page = PageMetadata(
        page=1,
        text=[
            TextMetadata("one", None, "8px", BoundingBox(0, 0, 1, 1)),
            TextMetadata("  ", None, "8px", BoundingBox(0, 0, 1, 1)),
            TextMetadata("two", None, "8px", BoundingBox(0, 0, 1, 1)),
        ],
    )
    assert batching.estimate_translation_batch({1: "x"}, 1, "p", "deepseek/model").spans == {1: "x"}
    assert batching.split_translation_batch(
        batching.estimate_translation_batch({1: "a", 2: "b"}, 1, "p", "model"),
        1,
        "p",
        "model",
    ) is not None
    assert batching.split_translation_batch(
        batching.estimate_translation_batch({1: "a"}, 1, "p", "model"), 1, "p", "model"
    ) is None
    assert batching.batch_page_spans(page, "p", "model", None, None)[0].spans == {
        0: "one",
        2: "two",
    }
    assert batching.batch_page_spans(
        PageMetadata(1, [TextMetadata(" ", None, "8px", BoundingBox(0, 0, 1, 1))]),
        "p",
        "model",
        None,
        None,
    ) == []
    assert batching.batch_page_spans(page, "p", "model", 4096, 2048)
    with pytest.raises(ValueError):
        batching.batch_page_spans(page, "p", "model", 512, None)


def test_batching_binary_searches_the_first_over_budget_interval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        batching,
        "estimate_translation_batch",
        lambda spans, page_number, prompt, model: batching.TranslationBatch(
            spans, len(spans), 1, prompt
        ),
    )
    page = PageMetadata(
        2,
        [
            TextMetadata(str(index), None, "8px", BoundingBox(0, 0, 1, 1))
            for index in range(5)
        ],
    )

    batches = batching.batch_page_spans(
        page,
        "prompt",
        "model",
        CONTEXT_SAFETY_TOKENS + 4,
        1,
    )

    assert [list(batch.spans) for batch in batches] == [[0, 1, 2], [3, 4]]


def test_compact_json_and_error_models() -> None:
    assert compact_json({"b": "é", "a": 1}) == '{"b":"é","a":1}'
    response_error = TranslationResponseError("bad", translations={1: "a"})
    assert response_error.translations == {1: "a"}
    assert TranslationResponseError("bad", retryable=False).retryable is False
    assert LlmOcrResponseError("bad", retryable=False, fallbackable=True).fallbackable
    assert LlmOcrResponseError("bad").retryable
