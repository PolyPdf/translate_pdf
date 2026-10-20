from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.ocr2pdf.model.ocr_provider_type import OcrProviderType
from translate_pdf.ocr2pdf.ocr2pdf import run_ocr2pdf_step
from translate_pdf.ocr2pdf.providers.ocr_provider_factory import OcrProviderFactory
from translate_pdf.shared.file_context.model.file_context import FileContext
from translate_pdf.shared.logging.utils.logging_config import configure_logging


def main() -> None:
    configure_logging()
    file_context = FileContext.from_name(
        # "READABLE_MEDICINE"
        # "READABLE_SOCRATES"
        "BOOK_INDEX"
        # "MULTIPLE_PAGE"
        # "MULTIPLE_PAGE_SCANNED"
        # "FULL_BOOK"
    )
    provider = OcrProviderFactory.create(OcrProviderType.RAPIDOCR)
    run_ocr2pdf_step(file_context, OCRConfig(), provider)


if __name__ == "__main__":
    main()
