import json
from pathlib import Path

from ...shared.database.utils.run_repository import save_processing_run_step
from ...shared.litellm.model.token_usage import TokenUsage
from ...shared.output.model.constant import ARTIFACTS_DIRECTORY
from ...shared.write_run_metadata.utils.run_metadata import write_run_metadata
from ..model.constant import TEXT2PDF_FEATURE_NAME, TEXT2PDF_STEP_FILE_NAME


def write_text2pdf_step_report(
    run_id: int,
    output_file: Path | None,
    duration_seconds: float,
    *,
    success: bool,
    error_list: list[str],
    result: dict[str, object] | None = None,
    token_usage: TokenUsage,
    write_artifacts: bool = True,
) -> None:
    artifacts = (
        [output_file.as_posix()]
        if write_artifacts and success and output_file is not None
        else []
    )
    step_path = (
        output_file.parent / ARTIFACTS_DIRECTORY / TEXT2PDF_FEATURE_NAME
        / TEXT2PDF_STEP_FILE_NAME
        if output_file is not None
        else None
    )
    if write_artifacts and step_path is not None:
        step_path.parent.mkdir(parents=True, exist_ok=True)
        step_path.write_text(
            json.dumps(
                {
                    "success": success,
                    "status": "OK" if success else "ERROR",
                    "durationSeconds": duration_seconds,
                    "errorList": error_list,
                    "tokenUsage": token_usage,
                    "result": result,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        artifacts.append(step_path.as_posix())
    save_processing_run_step(
        run_id,
        TEXT2PDF_FEATURE_NAME,
        success,
        "OK" if success else "ERROR",
        error_list,
        artifacts,
        duration_seconds=duration_seconds,
        token_usage=token_usage,
        result=result,
    )
    if output_file is not None:
        write_run_metadata(run_id, run_path=output_file.parent)
