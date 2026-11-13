from pathlib import Path

from ...shared.database.utils.run_repository import save_processing_run_step
from ...shared.write_run_metadata.model.run_metadata import StepRun
from ...shared.write_run_metadata.utils.run_metadata import write_run_metadata
from ..model.constant import TRANSLATION_FEATURE_NAME
from ..model.metadata import TranslationMetadata
from .metadata import serialize_translation_metadata


def write_translation_step_report(
    run_id: int,
    output_file: Path,
    duration_seconds: float,
    success: bool,
    error_list: list[str],
    cached_pages: int,
    translated_pages: int,
    result: TranslationMetadata | None = None,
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
    save_processing_run_step(
        run_id,
        step["step"],
        step["success"],
        step["status"],
        step["errorList"],
        step["artifacts"],
        duration_seconds=step["durationSeconds"],
        cached_pages=step["cachedPages"],
        translated_pages=step["translatedPages"],
        result=serialize_translation_metadata(result) if result is not None else None,
    )
    write_run_metadata(run_id)
