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
        (font,),
        Text2PdfConfig(box_padding_rem=0.2),
        DocumentType.MANGA,
        LlmConfig("layout/model"),
    )

    assert placements[0].span_ids == (0,)
    assert image_calls[0][1]["model"] == "layout/model"
    assert complete_calls[0][2]["type"] == "json_schema"
    assert complete_calls[0][3]["disable_thinking"] is True
    request = complete_calls[0][1][1]["content"][0]["text"]
    assert '"translated_text":"hola"' in request
    assert '"fontIndices":[0]' in request
    assert LAYOUT_COORDINATE_SCALE == 1000
    document.close()


def test_layout_without_text_or_fonts_and_mismatched_sources() -> None:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page()
    ocr_page, translated = _pages(" ", " ")
    assert llm_layout.evaluate_page_layout(
        page, ocr_page, translated, (), Text2PdfConfig(), DocumentType.MANGA, LlmConfig("m")
    ) == []

    ocr_page, translated = _pages()
    with pytest.raises(ValueError, match="available font"):
        llm_layout.evaluate_page_layout(
            page, ocr_page, translated, (), Text2PdfConfig(), DocumentType.MANGA, LlmConfig("m")
        )
    mismatched = TranslatedPageMetadata(
        2,
        [TranslatedTextMetadata(TextTranslationMetadata("wrong", "hola"), None, "10px", BoundingBox(0, 0, 1, 1))],
    )
    with pytest.raises(ValueError, match="do not match"):
        llm_layout.evaluate_page_layout(
            page, ocr_page, mismatched, (_font(),), Text2PdfConfig(), DocumentType.MANGA, LlmConfig("m")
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
        page, *_pages(), (_font(),), Text2PdfConfig(), DocumentType.MANGA, LlmConfig("m")
    )

    assert result[0].font_index == 0
    assert len(prompts) == 2
    assert prompts[1].startswith(prompts[0])
    assert "Correct this validation issue" in prompts[1]
    document.close()


def test_layout_terminal_and_model_failures_are_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page(width=100, height=50)
    monkeypatch.setattr(llm_layout, "render_llm_page_image", lambda *args, **kwargs: "image")
    monkeypatch.setattr(llm_layout, "complete", lambda *args, **kwargs: _response("bad", "length"))
    with pytest.raises(RuntimeError, match="token limit"):
        llm_layout.evaluate_page_layout(page, *_pages(), (_font(),), Text2PdfConfig(), DocumentType.MANGA, LlmConfig("m"))

    monkeypatch.setattr(llm_layout, "complete", lambda *args, **kwargs: SimpleNamespace(choices=[]))
    with pytest.raises(PageLayoutValidationError, match="did not return a usable"):
        llm_layout.evaluate_page_layout(page, *_pages(), (_font(),), Text2PdfConfig(), DocumentType.MANGA, LlmConfig("m"))

    monkeypatch.setattr(llm_layout, "complete", lambda *args, **kwargs: _response("{\"placements\":[]}"))
    with pytest.raises(PageLayoutValidationError, match="must include placements"):
        llm_layout.evaluate_page_layout(page, *_pages(), (_font(),), Text2PdfConfig(), DocumentType.MANGA, LlmConfig("m"))

    monkeypatch.setattr(llm_layout, "complete", lambda *args, **kwargs: _response("  "))
    with pytest.raises(PageLayoutValidationError, match="returned empty text"):
        llm_layout.evaluate_page_layout(page, *_pages(), (_font(),), Text2PdfConfig(), DocumentType.MANGA, LlmConfig("m"))
    document.close()


def test_layout_exhaustion_guard_runs_when_attempt_limit_is_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page(width=100, height=50)
    monkeypatch.setattr(llm_layout, "render_llm_page_image", lambda *args, **kwargs: "image")
    monkeypatch.setattr(llm_layout, "LAYOUT_MAX_ATTEMPTS", 0)

    with pytest.raises(RuntimeError, match="attempts exhausted"):
        llm_layout.evaluate_page_layout(
            page,
            *_pages(),
            (_font(),),
            Text2PdfConfig(),
            DocumentType.MANGA,
            LlmConfig("m"),
        )
    document.close()
