import json
from pathlib import Path

from ...shared.database.utils.run_repository import save_processing_run_step
from ...shared.litellm.model.token_usage import TokenUsage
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
    *,
    token_usage: TokenUsage,
    write_artifacts: bool,
    result: TranslationMetadata | None = None,
) -> None:
    artifact_paths = [output_file.as_posix()] if write_artifacts else []
    if write_artifacts and not success:
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text(
            json.dumps(
                {
                    "step": TRANSLATION_FEATURE_NAME,
                    "durationSeconds": duration_seconds,
                    "cachedPages": cached_pages,
                    "translatedPages": translated_pages,
                    "success": success,
                    "status": "ERROR",
                    "errorList": error_list,
                    "tokenUsage": token_usage,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    step: StepRun = {
        "step": TRANSLATION_FEATURE_NAME,
        "durationSeconds": duration_seconds,
        "cachedPages": cached_pages,
        "translatedPages": translated_pages,
        "success": success,
        "status": "OK" if success else "ERROR",
        "errorList": error_list,
        "artifacts": artifact_paths,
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
        cached_pages=step["cachedPages"],
        translated_pages=step["translatedPages"],
        token_usage=step["tokenUsage"],
        result=serialize_translation_metadata(result) if result is not None else None,
    )
    write_run_metadata(run_id, run_path=output_file.parent)
