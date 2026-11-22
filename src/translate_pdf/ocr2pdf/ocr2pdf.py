from pathlib import Path

from ..shared.database.utils.document_repository import (
    get_document_by_sha256,
    get_or_create_document,
    get_pdf_page_count,
    hash_ocr_configuration,
    sha256_file,
)
from ..shared.database.utils.run_repository import create_processing_run
from ..shared.file_context.model.file_context import FileContext
from ..shared.output.utils.output import (
    generate_run_path,
    get_document_file_path,
    get_output_file_name,
    store_document_file,
)
from ..shared.pdf.utils.validation import validate_pdf
from ..shared.write_run_metadata.model.constant import RUN_LOG_FILE_NAME
from .model.constant import OCR2PDF_FEATURE_NAME
from .model.metadata import Ocr2PdfMetadata
from .model.ocr_config import OCRConfig
from .providers.ocr_provider import OcrProvider
from .utils.pdf_text_extraction import process_pdf_text_extraction


def run_ocr2pdf_step(
    file_context: FileContext,
    ocr_config: OCRConfig,
    ocr_provider: OcrProvider,
    *,
    no_cache: bool = False,
    write_artifacts: bool = True,
    run_path: Path | None = None,
    app_config_summary: dict[str, object] | None = None,
    run_log_path: Path | None = None,
) -> Ocr2PdfMetadata:
    input_file = file_context.input_file_path
    validate_pdf(input_file)
    active_run_path = run_path or generate_run_path(file_context.output_path)
    file_sha256 = sha256_file(input_file)
    document = get_document_by_sha256(file_sha256)
    document_file = Path(document.file_path) if document is not None else None
    document_file_is_valid = (
        document_file is not None
        and document_file.is_file()
        and sha256_file(document_file) == file_sha256
    )
    cached_file = get_document_file_path(
        input_file,
        file_context.output_path,
        file_sha256,
    )
    if document is not None and document_file_is_valid and document_file is not None:
        if document_file.resolve() == cached_file.resolve():
            cached_file = document_file
        else:
            cached_file = store_document_file(
                document_file,
                file_context.output_path,
                file_sha256,
            )
        total_pages = document.total_pages
    else:
        cached_file = store_document_file(
            input_file,
            file_context.output_path,
            file_sha256,
        )
        page_count = ocr_provider.get_page_count(cached_file)
        if page_count is None or page_count < 1:
            page_count = get_pdf_page_count(cached_file)
        total_pages = page_count
    document = get_or_create_document(
        cached_file,
        input_file.name,
        file_sha256,
        total_pages,
    )
    if document is None:
        raise RuntimeError("Document cache registration failed")
    extraction_config_sha256 = hash_ocr_configuration(
        ocr_provider.name,
        ocr_config,
    )
    output_file = get_output_file_name(
        active_run_path,
        OCR2PDF_FEATURE_NAME,
        file_context.name,
        create_parent=write_artifacts,
    )
    run_id = create_processing_run(document.id, active_run_path, app_config_summary)
    return process_pdf_text_extraction(
        cached_file,
        output_file,
        run_id,
        ocr_config,
        ocr_provider,
        document_id=document.id,
        extraction_config_sha256=extraction_config_sha256,
        input_artifact_path=cached_file,
        no_cache=no_cache,
        write_artifacts=write_artifacts,
        run_log_path=run_log_path or active_run_path / RUN_LOG_FILE_NAME,
    )
