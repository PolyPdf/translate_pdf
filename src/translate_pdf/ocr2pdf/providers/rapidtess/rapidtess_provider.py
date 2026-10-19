from ..pymupdf4llm.py_mu_pdf4llm_provider import PyMuPDF4LLMProvider


class RapidTessProvider(PyMuPDF4LLMProvider):
    @property
    def name(self) -> str:
        return "rapidtess"

    @property
    def _ocr_module_name(self) -> str:
        return "pymupdf4llm.ocr.rapidtess_api"
