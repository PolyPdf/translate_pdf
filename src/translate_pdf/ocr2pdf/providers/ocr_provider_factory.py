from ..model.ocr_provider_type import OcrProviderType
from .ocr_provider import OcrProvider
from .paddleocr.paddleocr_provider import PaddleOCRProvider
from .paddletess.paddletess_provider import PaddleTessProvider
from .pymupdf.py_mu_pdf_provider import PyMuPDFProvider
from .pymupdf4llm.py_mu_pdf4llm_provider import PyMuPDF4LLMProvider
from .rapidocr.rapidocr_provider import RapidOCRProvider
from .rapidtess.rapidtess_provider import RapidTessProvider


class OcrProviderFactory:
    @staticmethod
    def create(provider_type: OcrProviderType) -> OcrProvider:
        match provider_type:
            case OcrProviderType.PYMUPDF:
                return PyMuPDFProvider()
            case OcrProviderType.PYMUPDF4LLM:
                return PyMuPDF4LLMProvider()
            case OcrProviderType.RAPIDOCR:
                return RapidOCRProvider()
            case OcrProviderType.PADDLEOCR:
                return PaddleOCRProvider()
            case OcrProviderType.RAPIDTESS:
                return RapidTessProvider()
            case OcrProviderType.PADDLETESS:
                return PaddleTessProvider()
            case _:
                raise ValueError("Unsupported OCR provider type")
