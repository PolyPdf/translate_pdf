import json
from collections.abc import Iterable
from pathlib import Path

from ..model.constant import STEP_FILE_NAME
from ..model.metadata import (
    BoundingBox,
    Ocr2PdfMetadata,
    PageMetadata,
    TextMetadata,
    TextSpan,
)


def extract_text_metadata(
    spans: Iterable[TextSpan],
) -> list[TextMetadata]:
    return [build_text_metadata(span) for span in spans if span["text"]]


def build_text_metadata(span: TextSpan) -> TextMetadata:
    x0, y0, x1, y1 = span["bbox"]
    font_size = float(span["size"])

    return TextMetadata(
        text=span["text"],
        font_family=_normalize_font_family(span.get("font")),
        font_size=f"{font_size:g}px",
        bounding_box=BoundingBox(
            x=float(x0),
            y=float(y0),
            width=float(x1 - x0),
            height=float(y1 - y0),
        ),
    )


def _normalize_font_family(font_family: str | None) -> str | None:
    if not font_family or font_family.casefold() == "untitled":
        return None
    return font_family


def write_ocr_metadata(
    run_path: Path,
    document_id: int,
    artifact_paths: list[Path],
    metadata: list[PageMetadata],
    ocr_provider: str,
    duration_seconds: float,
    need_ocr: bool,
    success: bool,
    status: str,
    error_list: list[str],
) -> tuple[Path, Ocr2PdfMetadata]:
    json_path = run_path / STEP_FILE_NAME
    output = Ocr2PdfMetadata(
        document_id=document_id,
        ocr_provider=ocr_provider,
        duration_seconds=duration_seconds,
        success=success,
        needed_ocr=need_ocr,
        status=status,
        error_list=error_list,
        artifacts=[path.as_posix() for path in [*artifact_paths, json_path]],
        data=metadata,
    )
    json_path.write_text(
        json.dumps(serialize_ocr_metadata(output), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return json_path, output


def serialize_text_metadata(text: TextMetadata) -> dict[str, object]:
    return {
        "text": text.text,
        "fontFamily": text.font_family,
        "fontSize": text.font_size,
        "boundingBox": {
            "x": text.bounding_box.x,
            "y": text.bounding_box.y,
            "width": text.bounding_box.width,
            "height": text.bounding_box.height,
        },
    }


def serialize_ocr_metadata(metadata: Ocr2PdfMetadata) -> dict[str, object]:
    return {
        "documentId": metadata.document_id,
        "ocr_provider": metadata.ocr_provider,
        "durationSeconds": metadata.duration_seconds,
        "success": metadata.success,
        "neededOcr": metadata.needed_ocr,
        "status": metadata.status,
        "errorList": metadata.error_list,
        "artifacts": metadata.artifacts,
        "data": [
            {
                "page": page.page,
                "text": [serialize_text_metadata(text) for text in page.text],
            }
            for page in metadata.data
        ],
    }
