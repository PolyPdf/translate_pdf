import json
from pathlib import Path

from ...database.utils.run_repository import (
    get_processing_run_app_config,
    get_processing_run_path,
    get_processing_run_steps,
)
from ...litellm.model.token_usage import TokenUsage
from ...litellm.utils.token_usage import empty_token_usage, merge_token_usage
from ..model.constant import RUN_FILE_NAME
from ..model.run_metadata import RunMetadata, StepRun


def write_run_metadata(run_id: int, *, run_path: Path | None = None) -> Path:
    active_run_path = run_path or get_processing_run_path(run_id)
    json_path = active_run_path / RUN_FILE_NAME
    steps: list[StepRun] = get_processing_run_steps(run_id)
    error_list = [error for step in steps for error in step["errorList"]]
    artifacts = list(
        dict.fromkeys(artifact for step in steps for artifact in step["artifacts"])
    )
    success = all(step["success"] for step in steps)
    status = "OK" if success else "ERROR"
    app_config = get_processing_run_app_config(run_id)
    _write_run_file(
        active_run_path,
        app_config,
        steps,
        success=success,
        status=status,
        error_list=error_list,
        artifacts=artifacts,
    )
    return json_path


def write_cached_run_metadata(
    run_path: Path,
    app_config: dict[str, object],
    artifact_path: Path,
) -> Path:
    return _write_run_file(
        run_path,
        app_config,
        [],
        success=True,
        status="CACHED",
        error_list=[],
        artifacts=[artifact_path.as_posix()],
    )


def write_initial_run_metadata(
    run_path: Path,
    app_config: dict[str, object],
) -> Path:
    return _write_run_file(
        run_path,
        app_config,
        [],
        success=False,
        status="RUNNING",
        error_list=[],
        artifacts=[],
    )


def write_failed_run_metadata(
    run_path: Path,
    app_config: dict[str, object],
    error_list: list[str],
) -> Path:
    return _write_run_file(
        run_path,
        app_config,
        [],
        success=False,
        status="ERROR",
        error_list=error_list,
        artifacts=[],
    )


def _write_run_file(
    run_path: Path,
    app_config: dict[str, object],
    steps: list[StepRun],
    *,
    success: bool,
    status: str,
    error_list: list[str],
    artifacts: list[str],
) -> Path:
    json_path = run_path / RUN_FILE_NAME
    token_usage: TokenUsage = empty_token_usage()
    for step in steps:
        token_usage = merge_token_usage(token_usage, step["tokenUsage"])
    output: RunMetadata = {
        "success": success,
        "status": status,
        "errorList": error_list,
        "artifacts": artifacts,
        "appConfig": app_config,
        "tokenUsage": token_usage,
        "steps": steps,
    }
    run_path.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return json_path
