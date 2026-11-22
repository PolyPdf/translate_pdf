import json

import pytest

from translate_pdf.ocr2pdf.model.metadata import BoundingBox
from translate_pdf.ocr2pdf.utils.layout_metadata import (
    _add_box_textlines_to_order,
    _add_lines_contained_in_box,
    _build_text,
    _line_center,
    _normalize_lines,
    _number,
    _ordered_lines,
    _source_lines,
    _span,
    object_fields,
    object_items,
    parse_layout_result,
)
from translate_pdf.ocr2pdf.utils.llm_ocr_response import (
    _as_mapping,
    _as_nonempty_string,
    _as_normalized_coordinate,
    _as_optional_font_family,
    _as_positive_number,
    _as_positive_number_or_zero,
    build_llm_ocr_response_format,
    parse_llm_ocr_response,
)
from translate_pdf.translate.model.translation_response_error import (
    TranslationResponseError,
)
from translate_pdf.translate.utils.response import (
    _unique_entries,
    build_translation_response_format,
    parse_translations,
    serialize_translation_request,
)

PAGE_BOUNDS = BoundingBox(x=10, y=20, width=200, height=100)
VALID_OCR_SPAN = {
    "text": " hello ",
    "fontFamily": "  Serif  ",
    "fontSize": 12,
    "boundingBox": {"x": 10, "y": 20, "width": 30, "height": 40},
}


def test_llm_ocr_response_valid_fenced_and_bare_json() -> None:
    expected = parse_llm_ocr_response(
        json.dumps({"spans": [VALID_OCR_SPAN]}), PAGE_BOUNDS
    )
    fenced = parse_llm_ocr_response(
        "\ufeff  ```JSON\n" + json.dumps({"spans": [VALID_OCR_SPAN]}) + "\n```  ",
        PAGE_BOUNDS,
    )

    assert fenced == expected
    assert expected[0].text == "hello"
    assert expected[0].font_family == "Serif"
    assert expected[0].font_size == "12px"
    assert expected[0].bounding_box == BoundingBox(12, 22, 6, 4)
    assert build_llm_ocr_response_format()["json_schema"]


@pytest.mark.parametrize(
    ("content", "error"),
    [
        ("  \ufeff  ", ValueError),
        ("{bad", ValueError),
        ("[]", TypeError),
        ('{"spans": null}', TypeError),
        ('{"spans": [false]}', TypeError),
        ('{"spans": []}', None),
        ('```other\n{}\n```', ValueError),
        ('```json\n{}', ValueError),
    ],
)
def test_llm_ocr_response_invalid_envelopes(content: str, error: type[Exception] | None) -> None:
    if error is None:
        assert parse_llm_ocr_response(content, PAGE_BOUNDS) == []
    else:
        with pytest.raises(error):
            parse_llm_ocr_response(content, PAGE_BOUNDS)


def test_llm_ocr_response_validates_fields_and_coordinates() -> None:
    for key, value, error in (
        ("text", "  ", ValueError),
        ("fontFamily", 2, TypeError),
        ("fontSize", True, ValueError),
        ("fontSize", 0, ValueError),
        ("fontSize", float("inf"), ValueError),
        ("boundingBox", [], TypeError),
    ):
        span = {**VALID_OCR_SPAN, key: value}
        with pytest.raises(error):
            parse_llm_ocr_response(json.dumps({"spans": [span]}), PAGE_BOUNDS)

    for key, value, error in (
        ("x", -1, ValueError),
        ("x", True, ValueError),
        ("x", 1001, ValueError),
        ("width", 0, ValueError),
        ("height", 0, ValueError),
        ("x", 980, ValueError),
        ("y", 970, ValueError),
    ):
        box = {**VALID_OCR_SPAN["boundingBox"], key: value}
        span = {**VALID_OCR_SPAN, "boundingBox": box}
        with pytest.raises(error):
            parse_llm_ocr_response(json.dumps({"spans": [span]}), PAGE_BOUNDS)

    assert _as_mapping({"x": 1}, "value") == {"x": 1}
    assert _as_nonempty_string(" x ", "value") == "x"
    assert _as_optional_font_family(None) is None
    assert _as_optional_font_family("  ") is None
    assert _as_optional_font_family(" Serif ") == "Serif"
    assert _as_positive_number(1, "value") == 1.0
    assert _as_normalized_coordinate(100, "x") == 100.0
    assert _as_positive_number_or_zero(0, "x") == 0.0
    with pytest.raises(TypeError):
        _as_mapping({1: "x"}, "value")
    with pytest.raises(ValueError):
        _as_nonempty_string(1, "value")
    with pytest.raises(ValueError):
        _as_positive_number_or_zero(float("nan"), "x")


def test_layout_metadata_validates_shapes_and_normalizes_lines() -> None:
    with pytest.raises(TypeError):
        object_fields([])
    with pytest.raises(TypeError):
        object_fields({1: "x"})
    assert object_fields({"x": 1}) == {"x": 1}
    assert object_items(None) == []
    assert object_items([]) == []
    with pytest.raises(TypeError):
        object_items({})
    with pytest.raises(TypeError):
        object_items([1])
    with pytest.raises(TypeError):
        _number(True)
    with pytest.raises(TypeError):
        _span({"text": 1})
    with pytest.raises(ValueError):
        _span({"text": "a", "bbox": [], "size": 1})
    with pytest.raises(TypeError):
        _span({"text": "a", "bbox": [0, 0, 1, 1], "size": False})

    raw_line = {"text": "abc", "bbox": [1, 2, 5, 8], "size": 10, "font": 4}
    line = _span(raw_line)
    lines = _normalize_lines([{"spans": [raw_line]}, {"spans": []}])
    assert line["font"] == ""
    assert _line_center(lines[0]) == (3, 5)
    assert _build_text(lines) == "abc\n\n"
    assert _source_lines(None, [{"textlines": [{"spans": [raw_line]}]}]) == [
        {"spans": [raw_line]}
    ]
    assert _source_lines([], []) == []


def test_layout_metadata_orders_native_lines_and_fallback_geometry() -> None:
    first = {"text": "first", "bbox": [0, 0, 10, 10], "size": 8, "font": "A"}
    second = {"text": "second", "bbox": [20, 20, 30, 30], "size": 9}
    lines = _normalize_lines([{"spans": [first]}, {"spans": [second]}])
    order: dict[int, None] = {}
    _add_box_textlines_to_order(
        order,
        {"textlines": [{"spans": [first]}]},
        {("first", (0.0, 0.0, 10.0, 10.0)): 0},
    )
    _add_box_textlines_to_order(
        order,
        {"textlines": [{"spans": [second]}]},
        {("first", (0.0, 0.0, 10.0, 10.0)): 0},
    )
    assert order == {0: None}
    _add_lines_contained_in_box(
        order, {"x0": 19, "y0": 19, "x1": 31, "y1": 31}, lines
    )
    assert order == {0: None, 1: None}
    ordered = _ordered_lines(
        [{
            "x0": 19,
            "y0": 19,
            "x1": 31,
            "y1": 31,
            "textlines": [{"spans": [second]}],
        }],
        lines,
    )
    assert [line[0]["text"] for line in ordered] == ["second", "first"]

    result = parse_layout_result(
        {
            "pages": [
                {
                    "page_number": 4,
                    "boxes": [],
                    "fulltext": [{"lines": [{"spans": [first]}]}],
                }
            ]
        },
        page_number=4,
        ocr_attempted=True,
    )
    assert result.text == "first\n"
    assert result.ocr_attempted is True
    assert result.metadata[0].font_family == "A"
    for invalid in ([], {"pages": []}, {"pages": [{"page_number": 3}]}):
        with pytest.raises((TypeError, ValueError)):
            parse_layout_result(invalid, page_number=4, ocr_attempted=False)


def test_translation_response_serialization_and_validation() -> None:
    assert serialize_translation_request(3, {1: "hello"}) == (
        '{"page":3,"spans":{"1":"hello"}}'
    )
    schema = build_translation_response_format({3, 1})
    assert schema["json_schema"]
    assert parse_translations(
        '\ufeff```json\n{"translations":{"1":" uno ","2":"dos"}}\n```',
        {1, 2},
    ) == {1: " uno ", 2: "dos"}
    assert parse_translations('{"translations":{}}', set()) == {}

    for text, expected, error in (
        ('[]', set(), TypeError),
        ('{"translations":[]}', set(), TypeError),
        ('{"translations":{"2":"extra"}}', {1}, ValueError),
        ('{"translations":{"1":" "}}', {1}, TranslationResponseError),
        ('{"translations":{"1":"a","1":"b"}}', {1}, ValueError),
    ):
        with pytest.raises(error):
            parse_translations(text, expected)
    with pytest.raises(ValueError):
        parse_translations('```yaml\n{"translations":{}}\n```', set())
    with pytest.raises(ValueError):
        _unique_entries([("a", 1), ("a", 2)])
    assert _unique_entries([("a", 1)]) == {"a": 1}
