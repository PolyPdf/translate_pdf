import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from translate_pdf.ocr2pdf.model.metadata import BoundingBox
from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.text2pdf.model.font_asset import FontAsset
from translate_pdf.text2pdf.model.text2pdf_config import Text2PdfConfig
from translate_pdf.text2pdf.model.text_line import TextLine
from translate_pdf.text2pdf.utils import font_evaluator
from translate_pdf.translate.model.translation_provider_config import (
    TranslationProviderConfig,
)


def _line(index: int) -> TextLine:
    return TextLine(str(index), f"target {index}", BoundingBox(0, index, 20, 10), None, 10, 10, index + 5)


def _font(family: str) -> FontAsset:
    return FontAsset(family, "Regular", Path(f"{family}.ttf"), metrics=object())


def test_resolve_font_config_precedence_and_inheritance() -> None:
    translation = TranslationProviderConfig(model="translate/model", api_base="https://api")
    config = Text2PdfConfig(font_selection=LlmConfig("explicit/model"))
    assert font_evaluator.resolve_font_llm_config(config, translation).model == "explicit/model"
    config = Text2PdfConfig(llm=LlmConfig("layout/model"))
    assert font_evaluator.resolve_font_llm_config(config, translation).model == "layout/model"
    inherited = font_evaluator.resolve_font_llm_config(
        Text2PdfConfig(font_selection_api_base="https://font"), translation
    )
    assert inherited.model == "translate/model"
    assert inherited.api_base == "https://font"
    changed = font_evaluator.resolve_font_llm_config(
        Text2PdfConfig(font_selection_model="custom/model"), translation
    )
    assert changed.model == "custom/model"
    assert changed.api_base is None


def test_font_recommendation_parser_filters_invalid_entries() -> None:
    allowed = {"serif": "Serif"}
    assert font_evaluator._parse_recommendations("not json", allowed) == {}
    assert font_evaluator._parse_recommendations("[]", allowed) == {}
    assert font_evaluator._parse_recommendations("{}", allowed) == {}
    entries: list[object] = [
        None,
        {"line_id": True, "font_family": "Serif", "font_size_scale": 1},
        {"line_id": "0", "font_family": "Serif", "font_size_scale": 1},
        {"line_id": 0, "font_family": 1, "font_size_scale": 1},
        {"line_id": 0, "font_family": "Serif", "font_size_scale": True},
        {"line_id": 0, "font_family": "Serif", "font_size_scale": "1"},
        {"line_id": 0, "font_family": "Serif", "font_size_scale": float("nan")},
        {"line_id": 0, "font_family": "Serif", "font_size_scale": 0.5},
        {"line_id": 0, "font_family": "Other", "font_size_scale": 1},
        {"line_id": 0, "font_family": "sErIf", "font_size_scale": 0.65},
        {"line_id": 2, "font_family": "Serif", "font_size_scale": 1.15},
    ]
    result = font_evaluator._parse_recommendations(json.dumps({"lines": entries}), allowed)
    assert result[0].family == "Serif"
    assert result[0].font_size_scale == 0.65
    assert result[2].font_size_scale == 1.15
    for content in ('{"lines": null}', 'null', '{"lines": {}}'):
        assert font_evaluator._parse_recommendations(content, allowed) == {}


def test_request_font_choices_handles_failures_and_responses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = LlmConfig("test/model")
    fonts = [_font("Serif")]
    lines = [_line(0)]

    def fail(*args: object, **kwargs: object) -> object:
        raise RuntimeError("private text")

    monkeypatch.setattr(font_evaluator, "complete", fail)
    assert font_evaluator._request_font_choices(1, 100, 200, lines, 0, fonts, llm_config=config) is None
    monkeypatch.setattr(font_evaluator, "complete", lambda *args, **kwargs: SimpleNamespace(choices=[]))
    assert font_evaluator._request_font_choices(1, 100, 200, lines, 0, fonts, llm_config=config) is None
    monkeypatch.setattr(font_evaluator, "complete", lambda *args, **kwargs: SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=None))]))
    assert font_evaluator._request_font_choices(1, 100, 200, lines, 0, fonts, llm_config=config) is None
    monkeypatch.setattr(font_evaluator, "complete", lambda *args, **kwargs: SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"lines":[]}'))]))
    assert font_evaluator._request_font_choices(1, 100, 200, lines, 0, fonts, llm_config=config) == '{"lines":[]}'


def test_evaluate_font_choices_batches_and_ignores_out_of_batch_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lines = [_line(index) for index in range(33)]
    fonts = [_font("Serif")]
    responses = iter(
        [
            json.dumps(
                {
                    "lines": [
                        {"line_id": 0, "font_family": "serif", "font_size_scale": 1},
                        {"line_id": 32, "font_family": "Serif", "font_size_scale": 1},
                    ]
                }
            ),
            json.dumps({"lines": [{"line_id": 32, "font_family": "Serif", "font_size_scale": 1}]}),
        ]
    )
    monkeypatch.setattr(font_evaluator, "_request_font_choices", lambda *args, **kwargs: next(responses))
    assert font_evaluator.evaluate_page_fonts(1, 100, 200, [], fonts, llm_config=LlmConfig("m")) == {}
    assert font_evaluator.evaluate_page_fonts(1, 100, 200, lines, [], llm_config=LlmConfig("m")) == {}
    result = font_evaluator.evaluate_page_fonts(1, 100, 200, lines, fonts, llm_config=LlmConfig("m"))
    assert set(result) == {0, 32}

    monkeypatch.setattr(font_evaluator, "_request_font_choices", lambda *args, **kwargs: None)
    assert font_evaluator.evaluate_page_fonts(1, 100, 200, [_line(0)], fonts, llm_config=LlmConfig("m")) == {}
