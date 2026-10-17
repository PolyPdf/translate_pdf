from ..pymupdf4llm.py_mu_pdf4llm_provider import PyMuPDF4LLMProvider


class RapidOCRProvider(PyMuPDF4LLMProvider):
    @property
    def name(self) -> str:
        return "rapidocr"

    @property
    def _ocr_module_name(self) -> str:
        return "pymupdf4llm.ocr.rapidocr_api"

    @property
    def _requires_tesseract(self) -> bool:
        return False
