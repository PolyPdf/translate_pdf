from .ocr_provider import OcrProvider
from .ocr_provider_type import OcrProviderType
from .py_mu_pdf4llm_provider import PyMuPDF4LLMProvider
from .py_mu_pdf_provider import PyMuPDFProvider


class OcrProviderFactory:
    @staticmethod
    def create(provider_type: OcrProviderType) -> OcrProvider:
        match provider_type:
            case OcrProviderType.PYMUPDF:
                return PyMuPDFProvider()
            case OcrProviderType.PYMUPDF4LLM:
                return PyMuPDF4LLMProvider()
            case _:
                raise ValueError("Unsupported OCR provider type")
