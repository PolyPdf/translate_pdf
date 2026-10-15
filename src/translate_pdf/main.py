from translate_pdf.ocr2pdf.ocr2pdf import run_ocr2pdf_step
from translate_pdf.shared.file_context.model.file_context import FileContext


def main() -> None:
    file_context = FileContext.from_name(
        # "READABLE_MEDICINE"
        # "BOOK_INDEX"
        # "MULTIPLE_PAGE"
        "FULL_BOOK"
    )
    run_ocr2pdf_step(file_context)


if __name__ == "__main__":
    main()
