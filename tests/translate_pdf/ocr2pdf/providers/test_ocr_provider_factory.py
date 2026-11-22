from collections.abc import Generator, Sequence
from pathlib import Path
from typing import cast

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


@pytest.mark.parametrize(
    ("provider_type", "expected"),
    [
        (OcrProviderType.PYMUPDF, PyMuPDFProvider),
        (OcrProviderType.PYMUPDF4LLM, PyMuPDF4LLMProvider),
        (OcrProviderType.RAPIDOCR, RapidOCRProvider),
        (OcrProviderType.RAPIDTESS, RapidTessProvider),
    ],
)
def test_factory_creates_builtin_providers(
    provider_type: OcrProviderType,
    expected: type[OcrProvider],
) -> None:
    assert isinstance(OcrProviderFactory.create(provider_type), expected)


def test_factory_requires_llm_config_for_llm_ocr() -> None:
    with pytest.raises(ValueError, match="requires an LlmOcrConfig"):
        OcrProviderFactory.create(OcrProviderType.LLM_OCR)

    result = OcrProviderFactory.create(OcrProviderType.LLM_OCR, LlmOcrConfig())
    assert isinstance(result, LlmOcrProvider)


def test_ocr_provider_contract_filters_requested_pages() -> None:
    class MinimalProvider(OcrProvider):
        @property
        def name(self) -> str:
            return "minimal"

        def extract_pages(
            self,
            input_path: Path,
            ocr_config: OCRConfig,
            page_numbers: Sequence[int] | None = None,
        ) -> Generator[OcrResult]:
            yield from (
                OcrResult(number, str(number), [], False)
                for number in (page_numbers or [1, 2, 3])
            )

    provider = MinimalProvider()
    assert [page.page_number for page in provider.extract_pages_for_numbers(
        Path("input.pdf"), OCRConfig(), [2]
    )] == [2]
    assert provider.get_page_count(Path("input.pdf")) is None
    assert provider.parallel_worker_factory() is None


def test_factory_rejects_unknown_provider_type() -> None:
    with pytest.raises(ValueError, match="Unsupported OCR provider"):
        OcrProviderFactory.create(cast(OcrProviderType, "unknown"))
