from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.ocr2pdf.ocr2pdf import run_ocr2pdf_step
from translate_pdf.shared.file_context.model.file_context import FileContext
from translate_pdf.shared.telemetry.utils.telemetry import configure_telemetry


def main() -> None:
    configure_telemetry()
    file_context = FileContext.from_name(
        # "READABLE_MEDICINE"
        # "BOOK_INDEX"
        "MULTIPLE_PAGE"
        # "FULL_BOOK"
        # "MULTIPLE_PAGE_SCANNED"
    )
    run_ocr2pdf_step(file_context, OCRConfig)


if __name__ == "__main__":
    main()
