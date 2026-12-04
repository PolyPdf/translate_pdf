from ..model.llm_ocr_config import LlmOcrConfig
from ..model.ocr_provider_type import OcrProviderType
from .llm_ocr.llm_ocr_provider import LlmOcrProvider
from .ocr_provider import OcrProvider
from .pymupdf.py_mu_pdf_provider import PyMuPDFProvider
from .pymupdf4llm.py_mu_pdf4llm_provider import PyMuPDF4LLMProvider
from .rapidocr.rapidocr_provider import RapidOCRProvider
from .rapidtess.rapidtess_provider import RapidTessProvider


class OcrProviderFactory:
    @staticmethod
    def create(
        provider_type: OcrProviderType | str,
        llm_ocr_config: LlmOcrConfig | None = None,
    ) -> OcrProvider:
        match provider_type:
            case OcrProviderType.LLM_OCR:
                if llm_ocr_config is None:
                    raise ValueError("llm_ocr requires an LlmOcrConfig")
                return LlmOcrProvider(llm_ocr_config)
            case OcrProviderType.PYMUPDF:
                return PyMuPDFProvider()
            case OcrProviderType.PYMUPDF4LLM:
                return PyMuPDF4LLMProvider()
            case OcrProviderType.RAPIDOCR:
                return RapidOCRProvider()
            case OcrProviderType.RAPIDTESS:
                return RapidTessProvider()
            case _:
                raise ValueError("Unsupported OCR provider type")
