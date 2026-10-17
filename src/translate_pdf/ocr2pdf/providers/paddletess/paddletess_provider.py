from ..pymupdf4llm.py_mu_pdf4llm_provider import PyMuPDF4LLMProvider


class PaddleTessProvider(PyMuPDF4LLMProvider):
    @property
    def name(self) -> str:
        return "paddletess"

    @property
    def _ocr_module_name(self) -> str:
        return (
            "translate_pdf.ocr2pdf.providers.paddletess.paddletess_api"
        )
