from ..shared.file_context.model.file_context import FileContext
from ..shared.output.utils.output import (
    copy_input_file,
    generate_run_path,
    get_output_file_name,
)
from .model.constant import OCR2PDF_FEATURE_NAME
from .model.metadata import Ocr2PdfMetadata
from .model.ocr_config import OCRConfig
from .providers.ocr_provider import OcrProvider
from .utils.pdf_text_extraction import process_pdf_text_extraction


def run_ocr2pdf_step(
    file_context: FileContext,
    ocr_config: OCRConfig,
    ocr_provider: OcrProvider,
) -> Ocr2PdfMetadata:
    run_path = generate_run_path(file_context.output_path)
    input_file = copy_input_file(file_context.input_file_path, run_path)
    output_file = get_output_file_name(
        run_path,
        OCR2PDF_FEATURE_NAME,
        file_context.name,
    )
    return process_pdf_text_extraction(
        input_file,
        run_path,
        output_file,
        ocr_config,
        ocr_provider,
    )
