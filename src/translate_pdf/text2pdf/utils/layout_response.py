import json
import re
from math import isfinite
from typing import Literal, cast

from ...ocr2pdf.model.metadata import BoundingBox
from ..model.constant import LAYOUT_COORDINATE_SCALE, UNMEASURED_LETTERING_SIZE
from ..model.layout_placement import LayoutPlacement


def build_layout_response_format(
    font_count: int, *, fit_all_to_box: bool = False
) -> dict[str, object]:
    box_schema = {
        "type": "object",
        "properties": {
            key: {"type": "number", "minimum": 0, "maximum": LAYOUT_COORDINATE_SCALE}
            for key in ("x", "y", "width", "height")
        },
        "required": ["x", "y", "width", "height"],
        "additionalProperties": False,
    }
    properties = {
        "spanIds": {"type": "array", "items": {"type": "integer"}, "minItems": 1},
        "boundingBox": box_schema,
        "eraseRegions": {"type": "array", "items": box_schema, "minItems": 1},
        "fontIndex": {"type": "integer", "minimum": 0, "maximum": font_count - 1},
        "fontSize": (
            {"type": "null"}
            if fit_all_to_box
            else {"type": ["number", "null"], "exclusiveMinimum": 0}
        ),
        "textColor": {"type": "string"},
        "backgroundColor": {"type": "string"},
        "alignment": {"type": "string", "enum": ["left", "center", "right", "justify"]},
        "bold": {"type": "boolean"},
        "italic": {"type": "boolean"},
        "rotation": {"type": "integer", "enum": [0, 90, 180, 270]},
    }
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "page_lettering",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "placements": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": properties,
                            "required": list(properties),
                            "additionalProperties": False,
                        },
                    }
                },
                "required": ["placements"],
                "additionalProperties": False,
            },
        },
    }


def parse_layout_placements(
    content: str,
    expected_ids: set[int],
    bounds: BoundingBox,
    font_count: int,
) -> list[LayoutPlacement]:
    try:
        payload: object = json.loads(content)
    except json.JSONDecodeError:
        raise ValueError("Page layout response is not valid JSON") from None
    entries = _mapping(payload).get("placements")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Page layout response must include placements")
    placements: list[LayoutPlacement] = []
    seen: set[int] = set()
    for entry in entries:
        placements.append(
            _parse_placement(entry, expected_ids, seen, bounds, font_count)
        )
    if seen != expected_ids:
        raise ValueError("Page layout omitted source spans")
    return placements


def _parse_placement(
    entry: object,
    expected_ids: set[int],
    seen: set[int],
    bounds: BoundingBox,
    font_count: int,
) -> LayoutPlacement:
    item = _mapping(entry)
    raw_ids = item.get("spanIds")
    if not isinstance(raw_ids, list) or not raw_ids:
        raise ValueError("Each placement must reference source spans")
    ids = tuple(_integer(value) for value in raw_ids)
    if len(set(ids)) != len(ids) or any(
        value not in expected_ids or value in seen for value in ids
    ):
        raise ValueError("Page layout contains unknown or repeated source span IDs")
    font_index = _integer(item.get("fontIndex"))
    if not 0 <= font_index < font_count:
        raise ValueError("Page layout selected an unavailable font")
    font_size = _parse_font_size(item, bounds)
    alignment = item.get("alignment")
    if alignment not in ("left", "center", "right", "justify"):
        raise ValueError("Page layout has invalid text alignment")
    rotation = _integer(item.get("rotation"))
    if rotation not in (0, 90, 180, 270):
        raise ValueError("Page layout has invalid rotation")
    erase_regions = item.get("eraseRegions")
    if not isinstance(erase_regions, list) or not erase_regions:
        raise ValueError("Page layout must include original lettering regions")
    placement = LayoutPlacement(
        span_ids=ids,
        bounding_box=_box(item.get("boundingBox"), bounds),
        erase_regions=tuple(_box(region, bounds) for region in erase_regions),
        font_index=font_index,
        font_size=font_size,
        text_color=_color(item.get("textColor")),
        background_color=_color(item.get("backgroundColor")),
        alignment=cast(Literal["left", "center", "right", "justify"], alignment),
        bold=_boolean(item.get("bold")),
        italic=_boolean(item.get("italic")),
        rotation=rotation,
    )
    seen.update(ids)
    return placement


def _parse_font_size(item: dict[str, object], bounds: BoundingBox) -> float:
    if "fontSize" not in item:
        raise ValueError("Page layout omitted fontSize")
    value = item["fontSize"]
    if value is None:
        return UNMEASURED_LETTERING_SIZE
    size = _number(value)
    if not 1 <= size <= max(bounds.width, bounds.height):
        raise ValueError("Page layout font size is outside the page limits")
    return size


def _mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise TypeError("Page layout must contain JSON objects with string keys")
    return cast(dict[str, object], value)


def _number(value: object) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
    ):
        raise ValueError("Page layout requires finite numeric values")
    return float(value)


def _integer(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("Page layout requires integer IDs and rotation")
    return value


def _boolean(value: object) -> bool:
    if not isinstance(value, bool):
        raise TypeError("Page layout requires boolean style flags")
    return value


def _color(value: object) -> str:
    if not isinstance(value, str) or re.fullmatch(r"#[0-9a-fA-F]{6}", value) is None:
        raise ValueError("Page layout colors must use #RRGGBB")
    return value


def _box(value: object, bounds: BoundingBox) -> BoundingBox:
    box = _mapping(value)
    x, y, width, height = (
        _number(box.get(key)) for key in ("x", "y", "width", "height")
    )
    if x < 0 or y < 0 or width <= 0 or height <= 0:
        raise ValueError(
            "Page layout boxes require positive dimensions and nonnegative positions"
        )
    if x + width > LAYOUT_COORDINATE_SCALE or y + height > LAYOUT_COORDINATE_SCALE:
        raise ValueError("Page layout box exceeds the page")
    return BoundingBox(
        bounds.x + bounds.width * x / LAYOUT_COORDINATE_SCALE,
        bounds.y + bounds.height * y / LAYOUT_COORDINATE_SCALE,
        bounds.width * width / LAYOUT_COORDINATE_SCALE,
        bounds.height * height / LAYOUT_COORDINATE_SCALE,
    )
