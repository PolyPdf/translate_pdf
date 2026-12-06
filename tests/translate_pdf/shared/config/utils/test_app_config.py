from pathlib import Path

import pytest

from translate_pdf.shared.config.model.app_config_error import AppConfigError
from translate_pdf.shared.config.utils import app_config


def test_load_app_config_defaults_and_parse_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    missing = tmp_path / "missing.yml"
    assert app_config.load_app_config(missing).document_name
    malformed = tmp_path / "malformed.yml"
    malformed.write_text("global: [", encoding="utf-8")
    with pytest.raises(AppConfigError, match="Invalid YAML"):
        app_config.load_app_config(malformed)
    invalid = tmp_path / "invalid.yml"
    invalid.write_text("global: {unknown: true}", encoding="utf-8")
    with pytest.raises(AppConfigError, match="Invalid application config"):
        app_config.load_app_config(invalid)
    with pytest.raises(AppConfigError, match="Could not read"):
        app_config.load_app_config(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert app_config.load_app_config().document_name
    relative_config = Path("relative.yml")
    relative_config.write_text("global: {}\n", encoding="utf-8")
    assert app_config.load_app_config(relative_config).document_name


def test_parse_config_defaults_overrides_and_global_llm(tmp_path: Path) -> None:
    config = app_config._parse_app_config(
        {
            "global": {
                "no_cache": True,
                "write_artifacts": False,
                "document": {"name": "  sample  "},
                "paths": {"input": "in", "output": Path("out")},
                "llm": {
                    "model": "deepseek/global",
                    "context_window_tokens": 10000,
                    "max_output_tokens": 1000,
                    "API_KEY_LLM": None,
                },
            },
            "ocr": {
                "provider": "pymupdf",
                "language": "ENG",
                "dpi": "high",
                "max_workers": 3,
                "minimum_extracted_text_length": 0,
                "minimum_drawing_count_for_ocr": 0,
                "minimum_image_coverage_for_ocr": 0,
                "llm": {"model": "local/ignored"},
            },
            "translation": {
                "provider": "litellm",
                "source_language": "en-US",
                "target_language": "fr",
                "llm": {"model": "openai/ignored"},
            },
            "text2pdf": {
                "preserve_style": False,
                "font_size": 14,
                "font_family": " Serif ",
                "fonts_directory": "assets/fonts",
                "llm": {},
                "layout": {"model": "local/ignored"},
                "font_selection": {"model": "local/ignored"},
            },
        },
        tmp_path,
    )
    assert config.document_name == "sample"
    assert config.input_directory == tmp_path / "in"
    assert config.output_directory == tmp_path / "out"
    assert config.no_cache
    assert not config.write_artifacts
    assert config.ocr.max_workers == 3
    assert config.translation.model == "deepseek/global"
    assert config.translation.context_window_tokens == 10000
    assert config.text2pdf.fonts_directory == tmp_path / "assets/fonts"
    assert app_config.summarize_app_config(config)["document"]["sourceLanguage"] == "en-US"
    assert app_config.summarize_app_config(app_config._parse_app_config(None))["document"]["sourceLanguage"]


def test_end2end_configuration_paths_selection_judge_and_validation() -> None:
    config = app_config._parse_app_config(
        {
            "end2end": {
                "paths": {
                    "manifest": "src/translate_pdf/end2end/samples/suite.json",
                    "results": "data/end2end",
                },
                "final_language": "fra",
                "cases": ["case-a", "case-b"],
                "judge": {"model": "ollama_chat/gemma3:4b"},
            }
        }
    )
    assert config.end2end.final_language == "fra"
    assert config.end2end.cases == ("case-a", "case-b")
    assert config.end2end.manifest.is_absolute()
    assert config.end2end.results_directory.parts[-2:] == ("data", "end2end")
    assert config.end2end.judge is not None
    for cases in ([], {}, "case"):
        with pytest.raises(ValueError, match="non-empty list or null"):
            app_config._parse_app_config({"end2end": {"cases": cases}})


def test_parse_legacy_and_current_configuration_forms() -> None:
    defaults = app_config.AppConfig.defaults()
    provider, ocr = app_config._parse_ocr(
        {"llm_ocr": {"model": "ocr/model"}}, defaults
    )
    assert provider is defaults.ocr_provider
    assert ocr.llm_ocr.model == "ocr/model"
    with pytest.raises(ValueError, match="use only"):
        app_config._parse_ocr({"llm": {}, "llm_ocr": {}}, defaults)

    translation = app_config._parse_translation(
        {"model": "legacy/model", "source_language": None, "target_language": " DE "},
        defaults,
    )
    assert translation[1].model == "legacy/model"
    assert translation[2] is None
    assert translation[3] == "DE"
    nested = app_config._parse_translation(
        {"llm": {"model": "nested/model"}, "source_language": "en"}, defaults
    )
    assert nested[1].model == "nested/model"

    legacy_font = app_config._parse_app_config(
        {
            "global": {"llm": {"API_KEY_LLM": None}},
            "text2pdf": {"font_selection_model": "fonts/model", "font_selection_api_base": "https://local"},
        }
    )
    assert legacy_font.text2pdf.font_selection is not None
    assert legacy_font.text2pdf.font_selection.model == "fonts/model"
    inherited_font = app_config._parse_app_config(
            {"global": {"llm": {"API_KEY_LLM": None}}, "text2pdf": {"font_selection_api_base": "https://proxy"}}
    )
    assert inherited_font.text2pdf.font_selection is not None
    assert inherited_font.text2pdf.font_selection.api_base == "https://proxy"


def test_config_readers_cover_types_bounds_and_paths(tmp_path: Path) -> None:
    empty_keys: set[str] = set()
    for value, allowed, error in (
        (None, False, TypeError),
        (1, False, TypeError),
        ({1: "x"}, False, TypeError),
        ({"x": 1}, True, ValueError),
    ):
        if value == {"x": 1}:
            with pytest.raises(error):
                app_config._reject_unknown_keys(value, empty_keys, "test")
        else:
            with pytest.raises(error):
                app_config._as_mapping(value, "test", allow_empty_document=allowed)
    assert app_config._as_mapping(None, "root", allow_empty_document=True) == {}
    app_config._reject_unknown_keys({"known": 1}, {"known"}, "test")
    assert app_config._read_path(Path("relative"), "path", tmp_path) == tmp_path / "relative"
    absolute_path = (tmp_path / "absolute").resolve()
    assert app_config._read_path(absolute_path, "path", tmp_path) == absolute_path
    assert app_config._read_enum(app_config.OCRDpi, "HIGH", "dpi") is app_config.OCRDpi.HIGH
    assert app_config._read_enum(app_config.OCRDpi, 300, "dpi") is app_config.OCRDpi.MEDIUM
    for value in (True, 999, "bad"):
        with pytest.raises(ValueError):
            app_config._read_enum(app_config.OCRDpi, value, "dpi")
    assert app_config._read_nonempty_string(" x ", "s") == "x"
    with pytest.raises(ValueError):
        app_config._read_nonempty_string(" ", "s")
    assert app_config._read_path(Path("/tmp/absolute"), "p", tmp_path).name == "absolute"
    assert app_config._read_path("relative", "p", tmp_path) == tmp_path / "relative"
    with pytest.raises(ValueError):
        app_config._read_path(" ", "p", tmp_path)
    assert app_config._read_boolean(False, "b") is False
    with pytest.raises(TypeError):
        app_config._read_boolean(0, "b")
    assert app_config._read_optional_nonempty_string(None, "s") is None
    assert app_config._read_optional_nonempty_string(" x ", "s") == "x"
    assert app_config._read_color("#A0b1C2", "c") == "#A0b1C2"
    for value in ("#fff", "#12345g", "red"):
        with pytest.raises(ValueError):
            app_config._read_color(value, "c")
    assert app_config._read_optional_positive_number(None, "n") is None
    assert app_config._read_optional_positive_number(1, "n") == 1.0
    for value in (True, "1", 0, float("inf")):
        with pytest.raises(ValueError):
            app_config._read_optional_positive_number(value, "n")
    assert app_config._read_nonnegative_number(0, "n") == 0
    for value in (True, "1", -1, float("nan")):
        with pytest.raises(ValueError):
            app_config._read_nonnegative_number(value, "n")
    assert app_config._read_language_tag("en-US", "language") == "en-US"
    for value in ("", "é", "a" * 36):
        with pytest.raises(ValueError):
            app_config._read_language_tag(value, "language")
    assert app_config._read_positive_integer(1, "i") == 1
    for value in (True, 0, 1.0):
        with pytest.raises(ValueError):
            app_config._read_positive_integer(value, "i")
    assert app_config._read_optional_positive_integer(None, "i") is None
    assert app_config._read_optional_positive_integer(1, "i") == 1
    assert app_config._read_nonnegative_integer(0, "i") == 0
    for value in (True, -1, 0.5):
        with pytest.raises(ValueError):
            app_config._read_nonnegative_integer(value, "i")
    assert app_config._read_fraction(0, "f") == 0
    assert app_config._read_fraction(1, "f") == 1
    with pytest.raises(TypeError):
        app_config._read_fraction(True, "f")
    infinity = float("inf")
    with pytest.raises(ValueError):
        app_config._read_fraction(infinity, "f")


def test_config_rejects_unknown_keys_and_invalid_overrides() -> None:
    for raw in (
        {"unexpected": True},
        {"global": {"extra": True}},
        {"global": {"document": {"extra": True}}},
        {"global": {"paths": {"extra": True}}},
        {"ocr": {"extra": True}},
        {"translation": {"extra": True}},
        {"translation": {"llm": {}, "extra": True}},
        {"text2pdf": {"extra": True}},
        {"global": {"llm": {"extra": True}}},
    ):
        with pytest.raises((TypeError, ValueError)):
            app_config._parse_app_config(raw)
    for raw in (
        {"global": {"no_cache": 1}},
        {"global": {"write_artifacts": "false"}},
        {"global": {"document": {"name": " "}}},
        {"ocr": {"max_workers": 0}},
        {"ocr": {"language": "unknown"}},
        {"translation": {"source_language": "é"}},
        {"translation": {"target_language": ""}},
        {"text2pdf": {"font_size": -1}},
        {"text2pdf": {"background_color": "red"}},
        {"text2pdf": {"preserve_style": "yes"}},
        {"global": {"llm": {"API_KEY_LLM": "${MISSING_TEST_KEY}"}}},
    ):
        with pytest.raises((TypeError, ValueError)):
            app_config._parse_app_config(raw)


def test_llm_parsing_uses_global_values_and_validates_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    defaults = app_config.AppConfig.defaults().translation
    monkeypatch.setenv("TEST_LLM_API_KEY", "secret")
    parsed = app_config._parse_llm_config(
        {"model": "local/model", "API_KEY_LLM": "local"},
        defaults,
        "translation.llm",
        global_llm={"model": "global/model", "API_KEY_LLM": "${TEST_LLM_API_KEY}"},
    )
    assert parsed.model == "global/model"
    assert parsed.api_key == "secret"
    assert parsed.api_base == defaults.api_base
    with pytest.raises(ValueError, match="translation.llm settings"):
        app_config._parse_llm_config({"model": " "}, defaults, "translation.llm")
    assert app_config._parse_llm_config(None, defaults, "translation.llm") == defaults
