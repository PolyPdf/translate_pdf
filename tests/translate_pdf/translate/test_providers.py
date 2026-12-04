from inspect import getattr_static
from pathlib import Path
from types import SimpleNamespace

import pytest

from translate_pdf.ocr2pdf.model.llm_ocr_config import LlmOcrConfig
from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.ocr2pdf.model.ocr_provider_type import OcrProviderType
from translate_pdf.ocr2pdf.model.ocr_result import OcrResult
from translate_pdf.ocr2pdf.providers.llm_ocr.llm_ocr_provider import LlmOcrProvider
from translate_pdf.ocr2pdf.providers.ocr_provider import OcrProvider
from translate_pdf.ocr2pdf.providers.ocr_provider_factory import OcrProviderFactory
from translate_pdf.ocr2pdf.providers.pymupdf.py_mu_pdf_provider import PyMuPDFProvider
from translate_pdf.ocr2pdf.providers.pymupdf4llm.py_mu_pdf4llm_provider import (
    PyMuPDF4LLMProvider,
)
from translate_pdf.ocr2pdf.providers.rapidocr.rapidocr_provider import RapidOCRProvider
from translate_pdf.ocr2pdf.providers.rapidtess.rapidtess_provider import (
    RapidTessProvider,
)
from translate_pdf.translate.model.translation_provider_config import (
    TranslationProviderConfig,
)
from translate_pdf.translate.model.translation_provider_type import (
    TranslationProviderType,
)
from translate_pdf.translate.model.translation_response_error import (
    TranslationResponseError,
)
from translate_pdf.translate.providers.litellm.litellm_translation_provider import (
    LiteLLMTranslationProvider,
)
from translate_pdf.translate.providers.translation_provider import TranslationProvider
from translate_pdf.translate.providers.translation_provider_factory import (
    TranslationProviderFactory,
)


def test_provider_factories_and_base_contracts(monkeypatch: pytest.MonkeyPatch) -> None:
    assert isinstance(OcrProviderFactory.create(OcrProviderType.PYMUPDF), PyMuPDFProvider)
    assert isinstance(OcrProviderFactory.create(OcrProviderType.PYMUPDF4LLM), PyMuPDF4LLMProvider)
    assert isinstance(OcrProviderFactory.create(OcrProviderType.RAPIDOCR), RapidOCRProvider)
    assert isinstance(OcrProviderFactory.create(OcrProviderType.RAPIDTESS), RapidTessProvider)
    assert isinstance(OcrProviderFactory.create(OcrProviderType.LLM_OCR, LlmOcrConfig()), LlmOcrProvider)
    with pytest.raises(ValueError, match="requires"):
        OcrProviderFactory.create(OcrProviderType.LLM_OCR)
    with pytest.raises(ValueError, match="Unsupported"):
        OcrProviderFactory.create("unknown")

    class FakeProvider(OcrProvider):
        @property
        def name(self) -> str:
            return "fake"

        def extract_pages(self, input_path: Path, ocr_config: OCRConfig, page_numbers: object = None):
            yield OcrResult(1, "one", [], False)
            yield OcrResult(2, "two", [], False)

    provider = FakeProvider()
    assert [result.page_number for result in provider.extract_pages_for_numbers(Path("x"), OCRConfig(), [2])] == [2]
    assert provider.get_page_count(Path("x")) is None
    assert provider.parallel_worker_factory() is None
    name_property = getattr_static(OcrProvider, "name")
    assert isinstance(name_property, property)
    name_getter = name_property.fget
    assert name_getter is not None
    with pytest.raises(NotImplementedError):
        name_getter(provider)
    with pytest.raises(NotImplementedError):
        list(OcrProvider.extract_pages(None, Path("x"), OCRConfig()))

    default_provider = TranslationProviderFactory.create(TranslationProviderType.LITELLM)
    custom = TranslationProviderFactory.create(
        TranslationProviderType.LITELLM, TranslationProviderConfig(model="local/model")
    )
    assert isinstance(default_provider, LiteLLMTranslationProvider)
    assert custom.model == "local/model"
    with pytest.raises(ValueError, match="Unsupported"):
        TranslationProviderFactory.create("other")
    for property_name in ("name", "model", "context_window_tokens", "max_output_tokens", "cache_identity"):
        prop = getattr(TranslationProvider, property_name)
        with pytest.raises(NotImplementedError):
            prop.fget(None)
    with pytest.raises(NotImplementedError):
        TranslationProvider.translate_batch(None, 1, {}, "prompt")


def test_litellm_translation_provider_properties_identity_and_responses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = TranslationProviderConfig(
        model="local/model", context_window_tokens=10000, max_output_tokens=1000, api_key="secret"
    )
    provider = LiteLLMTranslationProvider(config)
    assert provider.name == "litellm"
    assert provider.model == "local/model"
    assert provider.context_window_tokens == 10000
    assert provider.max_output_tokens == 1000
    assert len(provider.cache_identity) == 32
    assert provider.cache_identity == LiteLLMTranslationProvider(
        TranslationProviderConfig(
            model="local/model", context_window_tokens=10000, max_output_tokens=1000, api_key="other"
        )
    ).cache_identity
    complete_calls: list[tuple[object, ...]] = []

    def respond(*args: object, **kwargs: object) -> object:
        complete_calls.append(args)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason=None,
                    message=SimpleNamespace(content='{"translations":{"0":"bonjour"}}'),
                )
            ]
        )

    monkeypatch.setattr("translate_pdf.translate.providers.litellm.litellm_translation_provider.complete", respond)
    assert provider.translate_batch(3, {0: "hello"}, "translate") == {0: "bonjour"}
    assert complete_calls

    for choice, message, reason in (
        ([], None, "empty model response"),
        ([SimpleNamespace(finish_reason="content_filter", message=None)], None, "filtered"),
        ([SimpleNamespace(finish_reason="length", message=None)], None, "truncated"),
        ([SimpleNamespace(finish_reason=None, message=SimpleNamespace(content=None))], None, "empty model"),
        ([SimpleNamespace(finish_reason=None, message=SimpleNamespace(content="not json"))], None, "invalid or incomplete"),
        ([SimpleNamespace(finish_reason=None, message=SimpleNamespace(content='{"translations":{"0":" "}}'))], None, "invalid or incomplete"),
    ):
        del message
        monkeypatch.setattr(
            "translate_pdf.translate.providers.litellm.litellm_translation_provider.complete",
            lambda *args, values=choice, **kwargs: SimpleNamespace(choices=values),
        )
        with pytest.raises(TranslationResponseError, match=reason):
            provider.translate_batch(1, {0: "hi"}, "prompt")

    monkeypatch.setattr(
        "translate_pdf.translate.providers.litellm.litellm_translation_provider.complete",
        lambda *args, **kwargs: SimpleNamespace(choices=[SimpleNamespace(finish_reason=None, message=SimpleNamespace(content='{"translations":{"2":"wrong"}}'))]),
    )
    with pytest.raises(TranslationResponseError, match="invalid or incomplete"):
        provider.translate_batch(1, {0: "hi"}, "prompt")
