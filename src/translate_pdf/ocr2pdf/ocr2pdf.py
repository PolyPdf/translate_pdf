from pathlib import Path

import pymupdf

from ..shared.file_context.model.file_context import FileContext
from ..shared.output.utils.output import generate_run_path, get_output_file_name
from .model.constant import OCR2PDF_FEATURE_NAME
from .model.metadata import PageMetadata
from .utils.metadata import extract_text_metadata
from .utils.step_report import write_step_reports


def run_ocr2pdf(file_context: FileContext) -> None:
    run_path = generate_run_path(file_context.output_path)
    output_file = get_output_file_name(
        run_path,
        OCR2PDF_FEATURE_NAME,
        file_context.name,
    )
    ocr2pdf(file_context.input_file_path, run_path, output_file)


def ocr2pdf(input_path: Path, run_path: Path, output_file: Path) -> None:
    page_metadata: list[PageMetadata] = []

    try:
        with pymupdf.open(input_path) as doc, output_file.open("wb") as out:
            for page_index in range(doc.page_count):
                page_number = page_index + 1
                page = doc.load_page(page_index)
                text = page.get_text().encode(encoding="utf8")
                out.write(text)
                out.write(bytes((12,)))
                page_metadata.append(
                    {
                        "page": page_number,
                        "text": extract_text_metadata(page),
                    }
                )
    except Exception as exception:
        write_step_reports(
            run_path,
            output_file,
            page_metadata,
            success="false",
            status="ERROR",
            error_list=[str(exception)],
        )
        raise
    else:
        write_step_reports(
            run_path,
            output_file,
            page_metadata,
            success="true",
            status="OK",
            error_list=[],
        )
