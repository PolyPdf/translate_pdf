from ..pymupdf4llm.py_mu_pdf4llm_provider import PyMuPDF4LLMProvider


class PaddleOCRProvider(PyMuPDF4LLMProvider):
    @property
    def name(self) -> str:
        return "paddleocr"

    @property
    def _ocr_module_name(self) -> str:
        return (
            "translate_pdf.ocr2pdf.providers.paddleocr.paddleocr_api"
        )

    @property
    def _requires_tesseract(self) -> bool:
        return False
