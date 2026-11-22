import json
import re
from collections.abc import Sequence
from pathlib import Path


def model_directory(root: Path, model: str) -> Path:
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", model).strip("._")[:64] or "model"
    return root / name


def export_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def export_pdf(paths: Sequence[Path], content: bytes) -> None:
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def export_report(
    directory: Path,
    suite_id: int,
    report: dict[str, object],
    config: dict[str, object],
    *,
    run_directory: Path | None = None,
) -> None:
    # These are write-only views. Baselines and subsequent steps query PostgreSQL.
    for destination in (directory, run_directory or directory / "runs" / str(suite_id)):
        export_json(destination / "app-config.json", config)
        export_json(destination / "report.json", report)
