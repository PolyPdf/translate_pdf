import json
from collections.abc import Iterable
from pathlib import Path
from typing import cast

from ...shared.litellm.model.token_usage import TokenUsage
from ...shared.litellm.utils.token_usage import parse_token_usage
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
    run_id: int,
    document_id: int,
    artifact_paths: list[Path],
    metadata: list[PageMetadata],
    ocr_provider: str,
    duration_seconds: float,
    need_ocr: bool,
    success: bool,
    status: str,
    error_list: list[str],
    token_usage: TokenUsage,
    write_artifact: bool = True,
    low_confidence_pages: list[int] | None = None,
) -> tuple[Path, Ocr2PdfMetadata]:
    json_path = run_path / STEP_FILE_NAME
    artifacts = [path.as_posix() for path in artifact_paths]
    if write_artifact:
        artifacts.append(json_path.as_posix())
    output = Ocr2PdfMetadata(
        run_id=run_id,
        document_id=document_id,
        ocr_provider=ocr_provider,
        duration_seconds=duration_seconds,
        success=success,
        needed_ocr=need_ocr,
        status=status,
        error_list=error_list,
        artifacts=artifacts,
        token_usage=token_usage,
        data=metadata,
        low_confidence_pages=low_confidence_pages or [],
    )
    if write_artifact:
        json_path.write_text(
            json.dumps(serialize_ocr_metadata(output), ensure_ascii=False, indent=2)
            + "\n",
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
        "tokenUsage": metadata.token_usage,
        "lowConfidencePages": metadata.low_confidence_pages,
        "data": [
            {
                "page": page.page,
                "text": [serialize_text_metadata(text) for text in page.text],
            }
            for page in metadata.data
        ],
    }


def deserialize_ocr_metadata(value: object, run_id: int) -> Ocr2PdfMetadata:
    data = _as_dict(value)
    raw_pages = data.get("data")
    raw_artifacts = data.get("artifacts")
    raw_errors = data.get("errorList")
    raw_low_confidence = data.get("lowConfidencePages")
    if not isinstance(raw_pages, list):
        raise TypeError("Stored OCR run has an invalid page list")
    if not isinstance(raw_artifacts, list) or not all(
        isinstance(artifact, str) for artifact in raw_artifacts
    ):
        raise TypeError("Stored OCR run has an invalid artifact list")
    if not isinstance(raw_errors, list) or not all(
        isinstance(error, str) for error in raw_errors
    ):
        raise TypeError("Stored OCR run has an invalid error list")
    if not isinstance(raw_low_confidence, list):
        raise TypeError("Stored OCR run has an invalid low-confidence page list")
    return Ocr2PdfMetadata(
        run_id=run_id,
        document_id=_as_int(data.get("documentId")),
        ocr_provider=_as_str(data.get("ocr_provider")),
        duration_seconds=_as_float(data.get("durationSeconds")),
        success=_as_bool(data.get("success")),
        needed_ocr=_as_bool(data.get("neededOcr")),
        status=_as_str(data.get("status")),
        error_list=cast(list[str], raw_errors),
        artifacts=cast(list[str], raw_artifacts),
        token_usage=parse_token_usage(data.get("tokenUsage")),
        data=[_deserialize_page(page) for page in raw_pages],
        low_confidence_pages=[_as_int(page) for page in raw_low_confidence],
    )


def _deserialize_page(value: object) -> PageMetadata:
    page = _as_dict(value)
    raw_text = page.get("text")
    if not isinstance(raw_text, list):
        raise TypeError("Stored OCR page has an invalid text list")
    return PageMetadata(
        page=_as_int(page.get("page")),
        text=[_deserialize_text(text) for text in raw_text],
    )


def _deserialize_text(value: object) -> TextMetadata:
    text = _as_dict(value)
    bounding_box = _as_dict(text.get("boundingBox"))
    font_family = text.get("fontFamily")
    if font_family is not None and not isinstance(font_family, str):
        raise TypeError("Stored OCR font family has an invalid type")
    return TextMetadata(
        text=_as_str(text.get("text")),
        font_family=font_family,
        font_size=_as_str(text.get("fontSize")),
        bounding_box=BoundingBox(
            x=_as_float(bounding_box.get("x")),
            y=_as_float(bounding_box.get("y")),
            width=_as_float(bounding_box.get("width")),
            height=_as_float(bounding_box.get("height")),
        ),
    )


def _as_dict(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError("Stored OCR run metadata is invalid")
    return cast(dict[str, object], value)


def _as_str(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("Stored OCR text value has an invalid type")
    return value


def _as_int(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError("Stored OCR integer has an invalid type")
    return value


def _as_bool(value: object) -> bool:
    if not isinstance(value, bool):
        raise TypeError("Stored OCR boolean has an invalid type")
    return value


def _as_float(value: object) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise TypeError("Stored OCR number has an invalid type")
    return float(value)
