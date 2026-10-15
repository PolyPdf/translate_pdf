import logging
from pathlib import Path

import pymupdf

from ..shared.file_context.model.file_context import FileContext
from ..shared.output.utils.output import generate_run_path, get_output_file_name
from .model.constant import OCR2PDF_FEATURE_NAME
from .model.metadata import PageMetadata
from .model.ocr_config import OCRConfig
from .utils.metadata import extract_text_metadata
from .utils.ocr import get_ocr_reason
from .utils.step_report import write_step_reports

logger = logging.getLogger(__name__)


def run_ocr2pdf_step(
    file_context: FileContext,
    ocr_config: type[OCRConfig],
) -> None:
    run_path = generate_run_path(file_context.output_path)
    output_file = get_output_file_name(
        run_path,
        OCR2PDF_FEATURE_NAME,
        file_context.name,
    )
    process_pdf_text_extraction(
        file_context.input_file_path,
        run_path,
        output_file,
        ocr_config,
    )


def process_pdf_text_extraction(
    input_path: Path,
    run_path: Path,
    output_file: Path,
    ocr_config: type[OCRConfig],
) -> None:
    page_metadata: list[PageMetadata] = []
    need_ocr = False
    logger.info(
        "PDF text extraction started input: %s output: %s",
        input_path.as_posix(),
        output_file.as_posix(),
    )

    try:
        with pymupdf.open(input_path) as doc, output_file.open("wb") as out:
            for page_index in range(doc.page_count):
                page_number = page_index + 1
                page = doc.load_page(page_index)
                text = page.get_text()
                text_page = None
                ocr_reason = get_ocr_reason(page, text, ocr_config)
                if ocr_reason is not None:
                    need_ocr = True
                    logger.info(
                        "OCR detection applied on page %s: %s",
                        page_number,
                        ocr_reason,
                    )
                    text_page = page.get_textpage_ocr(
                        language=ocr_config.OCR_LANGUAGE,
                        dpi=ocr_config.OCR_DPI,
                        full=True,
                    )
                    text = page.get_text(textpage=text_page)

                out.write(text.encode(encoding="utf8"))
                out.write(bytes((12,)))
                page_metadata.append(
                    {
                        "page": page_number,
                        "text": extract_text_metadata(page, text_page),
                    }
                )
    except Exception as exception:
        logger.exception(
            "PDF text extraction failed input: %s output: %s",
            input_path.as_posix(),
            output_file.as_posix(),
        )
        write_step_reports(
            run_path,
            output_file,
            page_metadata,
            need_ocr=need_ocr,
            success=False,
            status="ERROR",
            error_list=[str(exception)],
        )
        raise
    else:
        logger.info(
            "PDF text extraction completed pages: %s used_ocr: %s output: %s",
            len(page_metadata),
            need_ocr,
            output_file.as_posix(),
        )
        write_step_reports(
            run_path,
            output_file,
            page_metadata,
            need_ocr=need_ocr,
            success=True,
            status="OK",
            error_list=[],
        )
