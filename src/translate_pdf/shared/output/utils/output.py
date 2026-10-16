from datetime import datetime
from pathlib import Path

from ..model.constant import ARTIFACTS_DIRECTORY, DEFAULT_OUTPUT_PATH


def generate_output_path(output_path: Path | None = None) -> Path:
    if output_path is None:
        output_path = Path(DEFAULT_OUTPUT_PATH)
    output_path.mkdir(parents=True, exist_ok=True)
    return output_path


def generate_run_path(output_path: Path | None = None) -> Path:
    current_time = datetime.now().strftime("%Y%m%d%H%M%S")
    run_path = generate_output_path(output_path) / current_time
    run_path.mkdir(parents=True, exist_ok=True)
    return run_path


def get_output_file_name(
    run_path: Path,
    feature_name: str,
    file_name: str,
) -> Path:
    artifacts_path = run_path / ARTIFACTS_DIRECTORY / feature_name
    artifacts_path.mkdir(parents=True, exist_ok=True)
    return artifacts_path / f"{file_name}.txt"
