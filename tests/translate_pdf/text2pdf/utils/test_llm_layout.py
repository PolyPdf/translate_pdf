import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import ImageFont

from translate_pdf.ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from translate_pdf.shared.document.model.document_type import DocumentType
from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.text2pdf.model.constant import LAYOUT_COORDINATE_SCALE
from translate_pdf.text2pdf.model.font_asset import FontAsset
from translate_pdf.text2pdf.model.page_layout_validation_error import (
    PageLayoutValidationError,
)
from translate_pdf.text2pdf.model.text2pdf_config import Text2PdfConfig
from translate_pdf.text2pdf.utils import llm_layout
from translate_pdf.translate.model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
)


def _font() -> FontAsset:
    path = Path(__file__).resolve().parents[4] / "fonts" / "Noto Sans" / "NotoSans-Variable.ttf"
    return FontAsset("Noto Sans", "Regular", path, ImageFont.truetype(path, size=20))


def _pages(
    source: str = "hello",
    translation: str = "hola",
) -> tuple[PageMetadata, TranslatedPageMetadata]:
    bounds = BoundingBox(1, 2, 10, 5)
    return (
        PageMetadata(2, [TextMetadata(source, "Serif", "10px", bounds)]),
        TranslatedPageMetadata(
            2,
            [TranslatedTextMetadata(TextTranslationMetadata(source, translation), None, "10px", bounds)],
        ),
    )


def _placement() -> dict[str, object]:
    box = {"x": 20, "y": 30, "width": 200, "height": 80}
    return {
        "spanIds": [0],
        "boundingBox": box,
        "eraseRegions": [box],
        "fontIndex": 0,
        "fontSize": 12,
        "textColor": "#000000",
        "backgroundColor": "#ffffff",
        "alignment": "center",
        "bold": False,
        "italic": False,
        "rotation": 0,
    }


def _response(content: object, finish_reason: str = "stop") -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason=finish_reason,
                message=SimpleNamespace(content=content),
            )
        ]
    )


def test_layout_request_payload_schema_and_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page(width=100, height=50)
    ocr_page, translated_page = _pages()
    font = _font()
    japanese_path = (
        Path(__file__).resolve().parents[4]
        / "fonts"
        / "Noto Sans JP"
        / "NotoSansJP-Variable.ttf"
    )
    japanese_font = FontAsset(
        "Noto Sans JP",
        "Regular",
        japanese_path,
        ImageFont.truetype(japanese_path, size=20),
    )
    image_calls: list[tuple[object, ...]] = []
    complete_calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        llm_layout,
        "render_llm_page_image",
        lambda *args, **kwargs: image_calls.append((args, kwargs)) or "data:image/png;base64,x",
    )
    monkeypatch.setattr(
        llm_layout,
        "complete",
        lambda config, messages, schema, **kwargs: complete_calls.append(
            (config, messages, schema, kwargs)
        )
        or _response(json.dumps({"placements": [_placement()]})),
    )

    placements = llm_layout.evaluate_page_layout(
        page,
        ocr_page,
        translated_page,
        (font, japanese_font),
        Text2PdfConfig(box_padding_rem=0.2),
        DocumentType.MANGA,
        LlmConfig("layout/model"),
        layout_cache_enabled=False,
    )

    assert placements[0].span_ids == (0,)
    assert image_calls[0][1]["model"] == "layout/model"
    assert complete_calls[0][2]["type"] == "json_schema"
    assert complete_calls[0][3]["disable_thinking"] is True
    request = complete_calls[0][1][1]["content"][0]["text"]
    assert '"translated_text":"hola"' in request
    assert '"fontIndices":[0,1]' in request
    assert LAYOUT_COORDINATE_SCALE == 1000
    document.close()


def test_layout_without_text_returns_no_placements() -> None:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page()
    ocr_page, translated = _pages(" ", " ")
    assert llm_layout.evaluate_page_layout(
        page, ocr_page, translated, (), Text2PdfConfig(), DocumentType.MANGA, LlmConfig("m")
    ) == []
    document.close()


def test_layout_rejects_missing_fonts() -> None:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page()
    ocr_page, translated = _pages()
    config = Text2PdfConfig()
    llm_config = LlmConfig("m")
    with pytest.raises(ValueError, match="available font"):
        llm_layout.evaluate_page_layout(
            page,
            ocr_page,
            translated,
            (),
            config,
            DocumentType.MANGA,
            llm_config,
        )
    document.close()


def test_layout_rejects_mismatched_source_pages() -> None:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page()
    ocr_page, _ = _pages()
    mismatched = TranslatedPageMetadata(
        2,
        [TranslatedTextMetadata(TextTranslationMetadata("wrong", "hola"), None, "10px", BoundingBox(0, 0, 1, 1))],
    )
    font = _font()
    config = Text2PdfConfig()
    llm_config = LlmConfig("m")
    with pytest.raises(ValueError, match="do not match"):
        llm_layout.evaluate_page_layout(
            page,
            ocr_page,
            mismatched,
            (font,),
            config,
            DocumentType.MANGA,
            llm_config,
        )
    document.close()


def test_layout_validation_retries_with_correction_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page(width=100, height=50)
    responses = iter([_response("not json"), _response(json.dumps({"placements": [_placement()]}))])
    prompts: list[str] = []
    monkeypatch.setattr(llm_layout, "render_llm_page_image", lambda *args, **kwargs: "image")

    def complete(config, messages, schema, **kwargs):
        prompts.append(messages[1]["content"][0]["text"])
        return next(responses)

    monkeypatch.setattr(llm_layout, "complete", complete)
    result = llm_layout.evaluate_page_layout(
        page,
        *_pages(),
        (_font(),),
        Text2PdfConfig(),
        DocumentType.MANGA,
        LlmConfig("m"),
        layout_cache_enabled=False,
    )

    assert result[0].font_index == 0
    assert len(prompts) == 2
    assert prompts[1].startswith(prompts[0])
    assert "Correct this validation issue" in prompts[1]
    document.close()


@pytest.mark.parametrize(
    ("response", "error_type", "message"),
    [
        (_response("bad", "length"), RuntimeError, "token limit"),
        (SimpleNamespace(choices=[]), PageLayoutValidationError, "did not return a usable"),
        (
            _response('{"placements":[]}'),
            PageLayoutValidationError,
            "must include placements",
        ),
        (_response("  "), PageLayoutValidationError, "returned empty text"),
    ],
)
def test_layout_terminal_and_model_failures_are_reported(
    monkeypatch: pytest.MonkeyPatch,
    response: object,
    error_type: type[Exception],
    message: str,
) -> None:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page(width=100, height=50)
    monkeypatch.setattr(llm_layout, "render_llm_page_image", lambda *args, **kwargs: "image")
    ocr_page, translated_page = _pages()
    fonts = (_font(),)
    config = Text2PdfConfig()
    llm_config = LlmConfig("m")
    monkeypatch.setattr(llm_layout, "complete", lambda *args, **kwargs: response)
    with pytest.raises(error_type, match=message):
        llm_layout.evaluate_page_layout(
            page,
            ocr_page,
            translated_page,
            fonts,
            config,
            DocumentType.MANGA,
            llm_config,
            layout_cache_enabled=False,
        )
    document.close()


def test_layout_exhaustion_guard_runs_when_attempt_limit_is_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page(width=100, height=50)
    monkeypatch.setattr(llm_layout, "render_llm_page_image", lambda *args, **kwargs: "image")
    monkeypatch.setattr(llm_layout, "LAYOUT_MAX_ATTEMPTS", 0)
    ocr_page, translated_page = _pages()
    fonts = (_font(),)
    config = Text2PdfConfig()
    llm_config = LlmConfig("m")

    with pytest.raises(RuntimeError, match="attempts exhausted"):
        llm_layout.evaluate_page_layout(
            page,
            ocr_page,
            translated_page,
            fonts,
            config,
            DocumentType.MANGA,
            llm_config,
            layout_cache_enabled=False,
        )
    document.close()


def test_layout_cache_hit_skips_model_call(monkeypatch: pytest.MonkeyPatch) -> None:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page(width=100, height=50)
    cached = {"placements": [_placement()]}
    monkeypatch.setattr(llm_layout, "render_llm_page_image", lambda *args, **kwargs: "image")
    monkeypatch.setattr(llm_layout, "get_cached_text2pdf_layout", lambda key: cached)
    monkeypatch.setattr(llm_layout, "complete", lambda *args, **kwargs: pytest.fail("cache should hit"))

    placements = llm_layout.evaluate_page_layout(
        page, *_pages(), (_font(),), Text2PdfConfig(), DocumentType.MANGA, LlmConfig("m")
    )

    assert placements[0].span_ids == (0,)
    document.close()


def test_invalid_layout_cache_falls_back_to_model_and_stores_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page(width=100, height=50)
    response = {"placements": [_placement()]}
    calls: list[object] = []
    monkeypatch.setattr(llm_layout, "render_llm_page_image", lambda *args, **kwargs: "image")
    monkeypatch.setattr(llm_layout, "get_cached_text2pdf_layout", lambda key: {"placements": []})
    monkeypatch.setattr(
        llm_layout,
        "complete",
        lambda *args, **kwargs: calls.append(args) or _response(json.dumps(response)),
    )
    monkeypatch.setattr(
        llm_layout,
        "save_cached_text2pdf_layout",
        lambda key, value: calls.append((key, value)) or response,
    )

    result = llm_layout.evaluate_page_layout(
        page, *_pages(), (_font(),), Text2PdfConfig(), DocumentType.MANGA, LlmConfig("m")
    )

    assert result[0].span_ids == (0,)
    assert len(calls) == 2
    document.close()


def test_layout_helpers_skip_empty_spans_and_reject_filtered_responses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ocr, translated = _pages(" ", " ")
    items, expected = llm_layout._collect_layout_items(ocr, translated)
    assert items == []
    assert expected == set()

    import pymupdf

    document = pymupdf.open()
    page = document.new_page(width=100, height=50)
    monkeypatch.setattr(llm_layout, "render_llm_page_image", lambda *args, **kwargs: "image")
    monkeypatch.setattr(llm_layout, "complete", lambda *args, **kwargs: _response("filtered", "content_filter"))
    ocr_page, translated_page = _pages()
    fonts = (_font(),)
    config = Text2PdfConfig()
    document_type = DocumentType.MANGA
    llm_config = LlmConfig("m")
    with pytest.raises(PageLayoutValidationError, match="usable answer"):
        llm_layout.evaluate_page_layout(
            page,
            ocr_page,
            translated_page,
            fonts,
            config,
            document_type,
            llm_config,
            layout_cache_enabled=False,
        )
    document.close()


def test_layout_payload_guard_rejects_nonobject_json_after_parser_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm_layout, "parse_layout_placements", lambda *args: [])
    bounds = BoundingBox(0, 0, 100, 100)
    expected_span_ids: set[int] = set()
    with pytest.raises(TypeError, match="must be a JSON object"):
        llm_layout._parse_layout_content("[]", expected_span_ids, bounds, 1, {})


def test_layout_cache_store_revalidates_the_persisted_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        llm_layout, "save_cached_text2pdf_layout", lambda key, response: {"placements": []}
    )
    placements = [_placement()]
    bounds = BoundingBox(0, 0, 100, 100)
    with pytest.raises(ValueError, match="must include placements"):
        llm_layout._store_layout_placements(
            b"key",
            {"placements": placements},
            {0},
            bounds,
            1,
            {0: (0,)},
            2,
            "model",
        )
