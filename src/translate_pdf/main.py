from translate_pdf.ocr2pdf.ocr2pdf import run_ocr2pdf
from translate_pdf.shared.file_context.model.file_context import FileContext
from translate_pdf.shared.file_context.model.sample_file_name import SampleFileName


def main() -> None:
    file_context = FileContext.from_name(
        SampleFileName.REGULAR_TEXT_INDEX_MULTIPAGE.value
    )
    run_ocr2pdf(file_context)


if __name__ == "__main__":
    main()
