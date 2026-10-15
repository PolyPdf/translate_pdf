import json
from pathlib import Path

from ..model.constant import RUN_FILE_NAME
from ..model.run_metadata import RunMetadata, StepRun


def write_run_metadata(run_path: Path, steps: list[StepRun]) -> Path:
    json_path = run_path / RUN_FILE_NAME
    error_list = [error for step in steps for error in step["errorList"]]
    success = all(step["success"] for step in steps)
    status = "OK" if success else "ERROR"
    output: RunMetadata = {
        "success": success,
        "status": status,
        "errorList": error_list,
        "steps": steps,
    }
    json_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return json_path
