from pathlib import Path

from ...shared.write_run_metadata.model.run_metadata import StepRun
from ...shared.write_run_metadata.utils.run_metadata import write_run_metadata
from ..model.constant import TRANSLATION_FEATURE_NAME


def write_translation_step_report(
    output_file: Path,
    duration_seconds: float,
    success: bool,
    error_list: list[str],
    cached_pages: int,
    translated_pages: int,
) -> None:
    step: StepRun = {
        "step": TRANSLATION_FEATURE_NAME,
        "durationSeconds": duration_seconds,
        "cachedPages": cached_pages,
        "translatedPages": translated_pages,
        "success": success,
        "status": "OK" if success else "ERROR",
        "errorList": error_list,
        "artifacts": [output_file.as_posix()] if success else [],
    }
    write_run_metadata(output_file.parents[2], [step])
