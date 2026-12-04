import json

import pytest

from translate_pdf.ocr2pdf.model.metadata import BoundingBox
from translate_pdf.text2pdf.utils.layout_response import (
    _boolean,
    _box,
    _color,
    _integer,
    _mapping,
    _number,
    _parse_font_size,
    build_layout_response_format,
    parse_layout_placements,
)

BOUNDS = BoundingBox(10, 20, 200, 100)
PLACEMENT = {
    "spanIds": [1],
    "boundingBox": {"x": 10, "y": 20, "width": 100, "height": 50},
    "eraseRegions": [{"x": 5, "y": 10, "width": 20, "height": 10}],
    "fontIndex": 0,
    "fontSize": 12,
    "textColor": "#ffffff",
    "backgroundColor": "#010203",
    "alignment": "center",
    "bold": False,
    "italic": True,
    "rotation": 90,
}


def _payload(*placements: object) -> str:
    return json.dumps({"placements": list(placements)})


def test_layout_response_format_and_valid_placement() -> None:
    schema = build_layout_response_format(2)
    assert schema["json_schema"]
    result = parse_layout_placements(_payload(PLACEMENT), {1}, BOUNDS, 1)
    assert result[0].span_ids == (1,)
    assert result[0].bounding_box == BoundingBox(12, 22, 20, 5)
    assert result[0].erase_regions == (BoundingBox(11, 21, 4, 1),)
    assert result[0].italic
    assert not result[0].bold


@pytest.mark.parametrize(
    ("content", "expected", "error"),
    [
        ("not json", {1}, ValueError),
        ('{"placements":[]}', {1}, ValueError),
        (_payload({"spanIds": []}), {1}, ValueError),
        (_payload({"spanIds": "1"}), {1}, ValueError),
        (_payload({"spanIds": [1]}), {1}, TypeError),
        (_payload([PLACEMENT]), {1}, TypeError),
        (_payload({**PLACEMENT, "spanIds": [1, 1]}), {1}, ValueError),
        (_payload({**PLACEMENT, "spanIds": [2]}), {1}, ValueError),
        (_payload({**PLACEMENT, "spanIds": [True]}), {1}, TypeError),
        (_payload({**PLACEMENT, "fontIndex": 2}), {1}, ValueError),
        (_payload({**PLACEMENT, "fontIndex": False}), {1}, TypeError),
        (_payload({**PLACEMENT, "fontSize": float("nan")}), {1}, ValueError),
        (_payload({**PLACEMENT, "fontSize": 0}), {1}, ValueError),
        (_payload({**PLACEMENT, "fontSize": 201}), {1}, ValueError),
        (_payload({**PLACEMENT, "alignment": "justify-left"}), {1}, ValueError),
        (_payload({**PLACEMENT, "rotation": 45}), {1}, ValueError),
        (_payload({**PLACEMENT, "rotation": 0.0}), {1}, TypeError),
        (_payload({**PLACEMENT, "eraseRegions": []}), {1}, ValueError),
        (_payload({**PLACEMENT, "bold": "false"}), {1}, TypeError),
        (_payload({**PLACEMENT, "textColor": "red"}), {1}, ValueError),
        (_payload({**PLACEMENT, "backgroundColor": None}), {1}, ValueError),
        (_payload({**PLACEMENT, "boundingBox": {"x": -1, "y": 0, "width": 1, "height": 1}}), {1}, ValueError),
        (_payload({**PLACEMENT, "boundingBox": {"x": 0, "y": 0, "width": 0, "height": 1}}), {1}, ValueError),
        (_payload({**PLACEMENT, "boundingBox": {"x": 990, "y": 0, "width": 20, "height": 1}}), {1}, ValueError),
        (_payload({**PLACEMENT, "spanIds": [1]}, {**PLACEMENT, "spanIds": [1]}), {1}, ValueError),
        (_payload(PLACEMENT), {1, 2}, ValueError),
        (_payload(PLACEMENT), set(), ValueError),
    ],
)
def test_layout_response_rejects_invalid_placements(
    content: str,
    expected: set[int],
    error: type[Exception],
) -> None:
    with pytest.raises(error):
        parse_layout_placements(content, expected, BOUNDS, 1)


def test_layout_response_helper_validation() -> None:
    assert _mapping({"x": 1}) == {"x": 1}
    assert _number(2) == 2.0
    assert _integer(2) == 2
    assert _boolean(True)
    assert _color("#AABBcc") == "#AABBcc"
    assert _box({"x": 1, "y": 2, "width": 3, "height": 4}, BOUNDS)
    for value in ([], {1: "x"}):
        with pytest.raises(TypeError):
            _mapping(value)
    for value in (True, "1", float("inf")):
        with pytest.raises(ValueError):
            _number(value)
    for value in (True, 1.0):
        with pytest.raises(TypeError):
            _integer(value)
    with pytest.raises(TypeError):
        _boolean(1)
    with pytest.raises(ValueError):
        _color("#fff")
    with pytest.raises(ValueError, match="omitted fontSize"):
        _parse_font_size({}, BOUNDS)
    assert _parse_font_size({"fontSize": None}, BOUNDS) == 16
