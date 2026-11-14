from pathlib import Path

from ...shared.database.utils.run_repository import save_processing_run_step
from ...shared.write_run_metadata.utils.run_metadata import write_run_metadata
from ..model.constant import TEXT2PDF_FEATURE_NAME


def write_text2pdf_step_report(
    run_id: int,
    output_file: Path,
    duration_seconds: float,
    *,
    success: bool,
    error_list: list[str],
) -> None:
    artifacts = [output_file.as_posix()] if success else []
    save_processing_run_step(
        run_id,
        TEXT2PDF_FEATURE_NAME,
        success,
        "OK" if success else "ERROR",
        error_list,
        artifacts,
        duration_seconds=duration_seconds,
    )
    write_run_metadata(run_id)
