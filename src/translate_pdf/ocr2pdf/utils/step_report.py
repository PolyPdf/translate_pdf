from pathlib import Path

from ...shared.database.utils.run_repository import save_processing_run_step
from ...shared.litellm.model.token_usage import TokenUsage
from ...shared.write_run_metadata.model.run_metadata import StepRun
from ...shared.write_run_metadata.utils.run_metadata import write_run_metadata
from ..model.constant import OCR2PDF_FEATURE_NAME
from ..model.metadata import Ocr2PdfMetadata, PageMetadata
from .metadata import serialize_ocr_metadata, write_ocr_metadata


def write_step_reports(
    run_id: int,
    document_id: int,
    input_file: Path,
    output_file: Path,
    page_metadata: list[PageMetadata],
    ocr_provider: str,
    duration_seconds: float,
    need_ocr: bool,
    success: bool,
    status: str,
    error_list: list[str],
    token_usage: TokenUsage,
    write_artifacts: bool = True,
    low_confidence_pages: list[int] | None = None,
) -> Ocr2PdfMetadata:
    artifact_paths = [input_file] if write_artifacts else []
    if write_artifacts and output_file.is_file():
        artifact_paths.append(output_file)
    step_path, step_metadata = write_ocr_metadata(
        output_file.parent,
        run_id,
        document_id,
        artifact_paths,
        page_metadata,
        ocr_provider,
        duration_seconds,
        need_ocr,
        success,
        status,
        error_list,
        token_usage,
        write_artifact=write_artifacts,
        low_confidence_pages=low_confidence_pages,
    )
    step_artifacts = [*artifact_paths, step_path] if write_artifacts else []
    step: StepRun = {
        "step": OCR2PDF_FEATURE_NAME,
        "durationSeconds": duration_seconds,
        "success": success,
        "status": status,
        "errorList": error_list,
        "artifacts": [path.as_posix() for path in step_artifacts],
        "tokenUsage": token_usage,
    }
    save_processing_run_step(
        run_id,
        step["step"],
        step["success"],
        step["status"],
        step["errorList"],
        step["artifacts"],
        duration_seconds=step["durationSeconds"],
        token_usage=step["tokenUsage"],
        result=serialize_ocr_metadata(step_metadata),
    )
    write_run_metadata(run_id, run_path=output_file.parent)
    return step_metadata
