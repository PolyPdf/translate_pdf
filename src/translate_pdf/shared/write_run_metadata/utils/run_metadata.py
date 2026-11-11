import json
from pathlib import Path
from typing import cast

from ..model.constant import RUN_FILE_NAME
from ..model.run_metadata import RunMetadata, StepRun


def write_run_metadata(run_path: Path, steps: list[StepRun]) -> Path:
    json_path = run_path / RUN_FILE_NAME
    steps_by_name: dict[str, StepRun] = {}
    if json_path.is_file():
        previous = cast(RunMetadata, json.loads(json_path.read_text(encoding="utf-8")))
        steps_by_name.update((step["step"], step) for step in previous["steps"])
    steps_by_name.update((step["step"], step) for step in steps)
    steps = list(steps_by_name.values())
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
