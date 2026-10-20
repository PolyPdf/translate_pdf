import json
from collections.abc import Iterable
from pathlib import Path

from ..model.constant import STEP_FILE_NAME
from ..model.metadata import (
    PageMetadata,
    StepMetadata,
    TextMetadata,
    TextSpan,
)


def extract_text_metadata(
    spans: Iterable[TextSpan],
) -> list[TextMetadata]:
    return [
        build_text_metadata(span)
        for span in spans
        if span["text"]
    ]


def build_text_metadata(span: TextSpan) -> TextMetadata:
    x0, y0, x1, y1 = span["bbox"]
    font_size = float(span["size"])

    return {
        "text": span["text"],
        "fontFamily": _normalize_font_family(span.get("font")),
        "fontSize": f"{font_size:g}px",
        "boundingBox": {
            "x": float(x0),
            "y": float(y0),
            "width": float(x1 - x0),
            "height": float(y1 - y0),
        },
    }


def _normalize_font_family(font_family: str | None) -> str | None:
    if not font_family or font_family.casefold() == "untitled":
        return None
    return font_family


def write_ocr_metadata(
    run_path: Path,
    artifact_paths: list[Path],
    metadata: list[PageMetadata],
    ocr_provider: str,
    duration_seconds: float,
    need_ocr: bool,
    success: bool,
    status: str,
    error_list: list[str],
) -> Path:
    json_path = run_path / STEP_FILE_NAME
    output: StepMetadata = {
        "ocr_provider": ocr_provider,
        "durationSeconds": duration_seconds,
        "success": success,
        "neededOcr": need_ocr,
        "status": status,
        "errorList": error_list,
        "artifacts": [path.as_posix() for path in [*artifact_paths, json_path]],
        "data": metadata,
    }
    json_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return json_path
