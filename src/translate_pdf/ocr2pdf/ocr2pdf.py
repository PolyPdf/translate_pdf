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
from ..shared.model.document import Document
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
    persist_source_path: bool = True,
    persist_run_path: bool = True,
) -> Ocr2PdfMetadata:
    input_file = file_context.input_file_path
    validate_pdf(input_file)
    active_run_path = run_path or generate_run_path(file_context.output_path)
    file_sha256 = sha256_file(input_file)
    document = get_document_by_sha256(file_sha256)
    cached_file, total_pages = _resolve_source_file(
        input_file,
        file_context.output_path,
        file_sha256,
        document,
        ocr_provider,
        persist_source_path,
    )
    document = get_or_create_document(
        cached_file if persist_source_path else None,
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
    run_id = create_processing_run(
        document.id,
        active_run_path if persist_run_path else None,
        app_config_summary,
    )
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


def _resolve_source_file(
    input_file: Path,
    output_path: Path,
    file_sha256: bytes,
    document: Document | None,
    ocr_provider: OcrProvider,
    persist_source_path: bool,
) -> tuple[Path, int]:
    """Resolve the stored input and its page count for this OCR run."""
    if not persist_source_path:
        cached_file = input_file
        if document is not None:
            return cached_file, document.total_pages
        return cached_file, _page_count(cached_file, ocr_provider)

    document_file = (
        _stored_file_path(document, file_sha256)
        if document is not None
        else None
    )
    if document is not None and document_file is not None:
        expected_file = get_document_file_path(input_file, output_path, file_sha256)
        if document_file.resolve() == expected_file.resolve():
            return document_file, document.total_pages
        return (
            store_document_file(document_file, output_path, file_sha256),
            document.total_pages,
        )

    cached_file = store_document_file(input_file, output_path, file_sha256)
    return cached_file, _page_count(cached_file, ocr_provider)


def _stored_file_path(document: Document, file_sha256: bytes) -> Path | None:
    if document.file_path is None:
        return None
    document_file = Path(document.file_path)
    if not document_file.is_file() or sha256_file(document_file) != file_sha256:
        return None
    return document_file


def _page_count(path: Path, ocr_provider: OcrProvider) -> int:
    page_count = ocr_provider.get_page_count(path)
    if page_count is None or page_count < 1:
        return get_pdf_page_count(path)
    return page_count
