import json
from pathlib import Path

from ...database.utils.run_repository import (
    get_processing_run_path,
    get_processing_run_steps,
)
from ..model.constant import RUN_FILE_NAME
from ..model.run_metadata import RunMetadata, StepRun


def write_run_metadata(run_id: int) -> Path:
    run_path = get_processing_run_path(run_id)
    json_path = run_path / RUN_FILE_NAME
    steps: list[StepRun] = get_processing_run_steps(run_id)
    error_list = [error for step in steps for error in step["errorList"]]
    artifacts = list(
        dict.fromkeys(artifact for step in steps for artifact in step["artifacts"])
    )
    success = all(step["success"] for step in steps)
    status = "OK" if success else "ERROR"
    output: RunMetadata = {
        "success": success,
        "status": status,
        "errorList": error_list,
        "artifacts": artifacts,
        "steps": steps,
    }
    json_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return json_path
