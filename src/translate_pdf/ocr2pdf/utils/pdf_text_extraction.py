import logging
from contextlib import closing
from pathlib import Path
from time import perf_counter
from typing import BinaryIO

from ..model.metadata import PageMetadata
from ..model.ocr_config import OCRConfig
from ..model.ocr_result import OcrResult
from ..providers.ocr_provider import OcrProvider
from .step_report import write_step_reports

logger = logging.getLogger(__name__)


def _write_page_data(
    result: OcrResult,
    output: BinaryIO,
) -> PageMetadata:
    output.write(result.text.encode(encoding="utf8"))
    output.write(bytes((12,)))
    page_data: PageMetadata = {
        "page": result.page_number,
        "text": result.metadata,
    }
    return page_data


def process_pdf_text_extraction(
    input_path: Path,
    run_path: Path,
    output_file: Path,
    ocr_config: OCRConfig,
    ocr_provider: OcrProvider,
) -> None:
    started_at = perf_counter()
    page_metadata: list[PageMetadata] = []
    ocr_attempted = False
    logger.info(
        "PDF text extraction started input: %s output: %s",
        input_path.as_posix(),
        output_file.as_posix(),
    )

    try:
        with output_file.open("wb") as out, closing(
            ocr_provider.extract_pages(input_path, ocr_config)
        ) as pages:
            for result in pages:
                logger.warning(
                    "PDF page extracted page: %s provider: %s characters: %s "
                    "spans: %s ocr_attempted: %s native_fallback: %s",
                    result.page_number,
                    ocr_provider.name,
                    sum(not character.isspace() for character in result.text),
                    len(result.metadata),
                    result.ocr_attempted,
                    result.native_fallback,
                )
                ocr_attempted = ocr_attempted or result.ocr_attempted
                page_metadata.append(_write_page_data(result, out))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        duration_seconds = perf_counter() - started_at
        logger.error(
            "PDF text extraction failed input: %s output: %s error_type: %s",
            input_path.as_posix(),
            output_file.as_posix(),
            type(error).__name__,
        )
        write_step_reports(
            run_path,
            output_file,
            page_metadata,
            ocr_provider.name,
            duration_seconds,
            need_ocr=ocr_attempted,
            success=False,
            status="ERROR",
            error_list=[type(error).__name__],
        )
        raise
    else:
        duration_seconds = perf_counter() - started_at
        logger.info(
            "PDF text extraction completed pages: %s ocr_attempted: %s output: %s",
            len(page_metadata),
            ocr_attempted,
            output_file.as_posix(),
        )
        write_step_reports(
            run_path,
            output_file,
            page_metadata,
            ocr_provider.name,
            duration_seconds,
            need_ocr=ocr_attempted,
            success=True,
            status="OK",
            error_list=[],
        )
