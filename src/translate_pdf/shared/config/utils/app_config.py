from dataclasses import replace
from enum import Enum
from importlib import import_module
from math import isfinite
from pathlib import Path
from typing import Protocol, cast

from dotenv import load_dotenv

from ....ocr2pdf.model.ocr_config import OCRConfig
from ....ocr2pdf.model.ocr_dpi import OCRDpi
from ....ocr2pdf.model.ocr_language import OCRLanguage
from ....ocr2pdf.model.ocr_provider_type import OcrProviderType
from ....text2pdf.model.text2pdf_config import Text2PdfConfig
from ....translate.model.translation_provider_config import TranslationProviderConfig
from ....translate.model.translation_provider_type import TranslationProviderType
from ...litellm.model.constant import LLM_CONFIG_KEYS
from ...litellm.model.llm_config import LlmConfig
from ...litellm.utils.api_key import resolve_api_key
from ..model.app_config import AppConfig
from ..model.app_config_error import AppConfigError
from ..model.constant import APP_CONFIG_FILE_NAME, PROJECT_ROOT
from ..model.end2end_config import End2EndConfig


class _YamlModule(Protocol):
    YAMLError: type[Exception]

    def safe_load(self, stream: str) -> object: ...


# PyYAML has no bundled typing metadata, so keep its surface typed here.
_yaml = cast(_YamlModule, import_module("yaml"))


def load_app_config(path: Path | None = None) -> AppConfig:
    config_path = Path.cwd() / APP_CONFIG_FILE_NAME if path is None else path
    if not config_path.is_absolute():
        config_path = Path.cwd() / config_path
    load_dotenv(config_path.parent / ".env", override=False)

    try:
        yaml_text = config_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return AppConfig.defaults()
    except OSError as error:
        raise AppConfigError(
            f"Could not read application config at {config_path}: {error}"
        ) from error

    try:
        raw_config = _yaml.safe_load(yaml_text)
        return _parse_app_config(raw_config, config_path.parent)
    except _yaml.YAMLError as error:
        raise AppConfigError(
            f"Invalid YAML in application config at {config_path}: {error}"
        ) from error
    except (TypeError, ValueError) as error:
        raise AppConfigError(
            f"Invalid application config at {config_path}: {error}"
        ) from error


def _parse_app_config(
    raw_config: object, config_directory: Path | None = None
) -> AppConfig:
    defaults = AppConfig.defaults()
    base_directory = config_directory or Path.cwd()
    root = _as_mapping(raw_config, "root", allow_empty_document=True)
    _reject_unknown_keys(
        root,
        {
            "global",
            "ocr",
            "translation",
            "text2pdf",
            "end2end",
        },
        "root",
    )

    global_config = _as_mapping(root.get("global", {}), "global")
    _reject_unknown_keys(
        global_config,
        {"no_cache", "write_artifacts", "paths", "document", "llm"},
        "global",
    )
    no_cache = _read_boolean(
        global_config.get("no_cache", defaults.no_cache), "global.no_cache"
    )
    write_artifacts = _read_boolean(
        global_config.get("write_artifacts", defaults.write_artifacts),
        "global.write_artifacts",
    )
    raw_global_llm = global_config.get("llm", {})
    global_llm = (
        {} if raw_global_llm is None else _as_mapping(raw_global_llm, "global.llm")
    )
    _reject_unknown_keys(global_llm, set(LLM_CONFIG_KEYS), "global.llm")
    document = _as_mapping(global_config.get("document", {}), "global.document")
    _reject_unknown_keys(document, {"name"}, "global.document")
    document_name = _read_nonempty_string(
        document.get("name", defaults.document_name), "global.document.name"
    )

    paths = _as_mapping(global_config.get("paths", {}), "global.paths")
    _reject_unknown_keys(paths, {"input", "output"}, "global.paths")
    input_directory = _read_path(
        paths.get("input", defaults.input_directory),
        "global.paths.input",
        base_directory,
    )
    output_directory = _read_path(
        paths.get("output", defaults.output_directory),
        "global.paths.output",
        base_directory,
    )

    ocr_provider, ocr_config = _parse_ocr(root.get("ocr", {}), defaults, global_llm)
    (
        translation_provider,
        translation_config,
        source_language,
        target_language,
    ) = _parse_translation(root.get("translation", {}), defaults, global_llm)
    text2pdf_config = _parse_text2pdf(
        root.get("text2pdf", {}),
        defaults,
        base_directory,
        translation_config,
        ocr_config.llm_ocr.model,
        global_llm,
    )

    return AppConfig(
        document_name=document_name,
        input_directory=input_directory,
        output_directory=output_directory,
        no_cache=no_cache,
        write_artifacts=write_artifacts,
        ocr_provider=ocr_provider,
        ocr=ocr_config,
        text2pdf=text2pdf_config,
        translation_provider=translation_provider,
        translation=translation_config,
        source_language=source_language,
        target_language=target_language,
        end2end=_parse_end2end(root.get("end2end", {})),
    )


def _parse_end2end(raw: object) -> End2EndConfig:
    values = _as_mapping(raw, "end2end")
    _reject_unknown_keys(
        values,
        {
            "paths",
            "final_language",
            "file",
            "cases",
            "repetitions",
            "minimum_score",
            "maximum_drop",
            "baseline_suite_id",
            "judge",
        },
        "end2end",
    )
    defaults = End2EndConfig()
    paths = _as_mapping(values.get("paths", {}), "end2end.paths")
    _reject_unknown_keys(paths, {"manifest", "results"}, "end2end.paths")
    raw_cases = values.get("cases")
    cases: tuple[str, ...] | None = None
    if raw_cases is not None:
        if not isinstance(raw_cases, list) or not raw_cases:
            raise ValueError("end2end.cases must be a non-empty list or null")
        cases = tuple(
            _read_nonempty_string(item, "end2end.cases") for item in raw_cases
        )
    judge = values.get("judge")
    return End2EndConfig(
        manifest=_read_path(
            paths.get("manifest", defaults.manifest),
            "end2end.paths.manifest",
            PROJECT_ROOT,
        ),
        results_directory=_read_path(
            paths.get("results", defaults.results_directory),
            "end2end.paths.results",
            PROJECT_ROOT,
        ),
        final_language=_read_language_tag(
            values.get("final_language", defaults.final_language),
            "end2end.final_language",
        ),
        file=_read_optional_nonempty_string(values.get("file"), "end2end.file"),
        cases=cases,
        repetitions=_read_positive_integer(
            values.get("repetitions", defaults.repetitions), "end2end.repetitions"
        ),
        minimum_score=_read_nonnegative_number(
            values.get("minimum_score", defaults.minimum_score), "end2end.minimum_score"
        ),
        maximum_drop=_read_nonnegative_number(
            values.get("maximum_drop", defaults.maximum_drop), "end2end.maximum_drop"
        ),
        baseline_suite_id=_read_optional_positive_integer(
            values.get("baseline_suite_id"), "end2end.baseline_suite_id"
        ),
        judge=_parse_llm_config(
            judge, LlmConfig(model="ollama_chat/gemma3:4b"), "end2end.judge"
        )
        if judge is not None
        else None,
    )


def summarize_app_config(config: AppConfig) -> dict[str, object]:
    def llm_summary(llm: LlmConfig | None) -> dict[str, object] | None:
        if llm is None:
            return None
        return {
            "model": llm.model,
            "contextWindowTokens": llm.context_window_tokens,
            "maxOutputTokens": llm.max_output_tokens,
        }

    return {
        "document": {
            "name": config.document_name,
            "sourceLanguage": config.source_language or config.ocr.ocr_language.value,
            "targetLanguage": config.target_language,
        },
        "paths": {
            "input": config.input_directory.as_posix(),
            "output": config.output_directory.as_posix(),
        },
        "noCache": config.no_cache,
        "writeArtifacts": config.write_artifacts,
        "ocr": {
            "provider": config.ocr_provider.value,
            "language": config.ocr.ocr_language.value,
            "dpi": config.ocr.ocr_dpi.name.casefold(),
            "llm": llm_summary(config.ocr.llm_ocr),
        },
        "translation": {
            "provider": config.translation_provider.value,
            **(llm_summary(config.translation) or {}),
        },
        "text2pdf": {
            "llm": llm_summary(config.text2pdf.llm),
            "layout": llm_summary(config.text2pdf.layout),
            "fontSelection": llm_summary(config.text2pdf.font_selection),
            "preserveStyle": config.text2pdf.preserve_style,
            "fontFamily": config.text2pdf.font_family,
            "fontSize": config.text2pdf.font_size,
            "fontsDirectory": config.text2pdf.fonts_directory.as_posix(),
        },
    }


def _parse_text2pdf(
    raw_text2pdf: object,
    defaults: AppConfig,
    base_directory: Path,
    translation_config: TranslationProviderConfig,
    layout_model: str,
    global_llm: dict[str, object],
) -> Text2PdfConfig:
    text2pdf = _as_mapping(raw_text2pdf, "text2pdf")
    _reject_unknown_keys(
        text2pdf,
        {
            "background_color",
            "background_opacity",
            "text_color",
            "font_family",
            "font_size",
            "box_padding_rem",
            "font_selection_model",
            "font_selection_api_base",
            "fonts_directory",
            "font_selection",
            "layout",
            "preserve_style",
            "llm",
        },
        "text2pdf",
    )
    config = defaults.text2pdf
    # Null style overrides inherit defaults; visual preservation still selects
    # source colors from the page image when preserve_style is enabled.
    for name, default in {
        "background_color": config.background_color,
        "background_opacity": config.background_opacity,
        "text_color": config.text_color,
        "box_padding_rem": config.box_padding_rem,
    }.items():
        if text2pdf.get(name) is None:
            text2pdf[name] = default
    font_selection = (
        _parse_llm_config(
            text2pdf["font_selection"],
            LlmConfig(model=translation_config.model),
            "text2pdf.font_selection",
            global_llm=global_llm,
        )
        if text2pdf.get("font_selection") is not None
        else None
    )
    font_selection_model = _read_optional_nonempty_string(
        text2pdf.get("font_selection_model", config.font_selection_model),
        "text2pdf.font_selection_model",
    )
    font_selection_api_base = _read_optional_nonempty_string(
        text2pdf.get("font_selection_api_base", config.font_selection_api_base),
        "text2pdf.font_selection_api_base",
    )
    if (
        font_selection is None
        and text2pdf.get("llm") is None
        and global_llm
        and (font_selection_model is not None or font_selection_api_base is not None)
    ):
        legacy_font_config: LlmConfig
        if (
            font_selection_model is None
            or font_selection_model == translation_config.model
        ):
            legacy_font_config = replace(
                translation_config,
                api_base=font_selection_api_base or translation_config.api_base,
            )
        else:
            legacy_font_config = LlmConfig(
                model=font_selection_model,
                api_base=font_selection_api_base,
            )
        font_selection = _parse_llm_config(
            {},
            legacy_font_config,
            "text2pdf.font_selection",
            global_llm=global_llm,
        )
    try:
        return Text2PdfConfig(
            llm=(
                _parse_llm_config(
                    text2pdf["llm"],
                    LlmConfig(model=layout_model),
                    "text2pdf.llm",
                    global_llm=global_llm,
                )
                if text2pdf.get("llm") is not None
                else None
            ),
            layout=(
                _parse_llm_config(
                    text2pdf["layout"],
                    LlmConfig(model=layout_model),
                    "text2pdf.layout",
                    global_llm=global_llm,
                )
                if text2pdf.get("layout") is not None
                else None
            ),
            preserve_style=_read_boolean(
                text2pdf.get("preserve_style", config.preserve_style),
                "text2pdf.preserve_style",
            ),
            font_selection=font_selection,
            background_color=_read_color(
                text2pdf.get("background_color", config.background_color),
                "text2pdf.background_color",
            ),
            background_opacity=_read_fraction(
                text2pdf.get("background_opacity", config.background_opacity),
                "text2pdf.background_opacity",
            ),
            text_color=_read_color(
                text2pdf.get("text_color", config.text_color),
                "text2pdf.text_color",
            ),
            font_family=_read_optional_nonempty_string(
                text2pdf.get("font_family", config.font_family),
                "text2pdf.font_family",
            ),
            font_size=_read_optional_positive_number(
                text2pdf.get("font_size", config.font_size),
                "text2pdf.font_size",
            ),
            box_padding_rem=_read_nonnegative_number(
                text2pdf.get("box_padding_rem", config.box_padding_rem),
                "text2pdf.box_padding_rem",
            ),
            font_selection_model=font_selection_model,
            font_selection_api_base=font_selection_api_base,
            fonts_directory=_read_path(
                text2pdf.get("fonts_directory", config.fonts_directory),
                "text2pdf.fonts_directory",
                base_directory,
            ),
        )
    except ValueError as error:
        raise ValueError(f"text2pdf settings are invalid: {error}") from error


def _parse_ocr(
    raw_ocr: object,
    defaults: AppConfig,
    global_llm: dict[str, object] | None = None,
) -> tuple[OcrProviderType, OCRConfig]:
    ocr = _as_mapping(raw_ocr, "ocr")
    allowed_keys = {
        "provider",
        "language",
        "dpi",
        "max_workers",
        "minimum_extracted_text_length",
        "minimum_drawing_count_for_ocr",
        "minimum_image_coverage_for_ocr",
        "llm",
        "llm_ocr",
    }
    _reject_unknown_keys(ocr, allowed_keys, "ocr")

    provider = _read_enum(
        OcrProviderType, ocr.get("provider", defaults.ocr_provider), "ocr.provider"
    )
    if "llm" in ocr and "llm_ocr" in ocr:
        raise ValueError("use only ocr.llm; ocr.llm_ocr is the legacy name")
    llm_key = "llm" if "llm" in ocr else "llm_ocr"
    llm_ocr_config = _parse_llm_config(
        ocr.get(llm_key, {}),
        defaults.ocr.llm_ocr,
        f"ocr.{llm_key}",
        global_llm=global_llm,
    )
    ocr_config = replace(
        defaults.ocr,
        ocr_language=_read_enum(
            OCRLanguage,
            ocr.get("language", defaults.ocr.ocr_language),
            "ocr.language",
        ),
        ocr_dpi=_read_enum(OCRDpi, ocr.get("dpi", defaults.ocr.ocr_dpi), "ocr.dpi"),
        max_workers=_read_positive_integer(
            ocr.get("max_workers", defaults.ocr.max_workers), "ocr.max_workers"
        ),
        minimum_extracted_text_length=_read_nonnegative_integer(
            ocr.get(
                "minimum_extracted_text_length",
                defaults.ocr.minimum_extracted_text_length,
            ),
            "ocr.minimum_extracted_text_length",
        ),
        minimum_drawing_count_for_ocr=_read_nonnegative_integer(
            ocr.get(
                "minimum_drawing_count_for_ocr",
                defaults.ocr.minimum_drawing_count_for_ocr,
            ),
            "ocr.minimum_drawing_count_for_ocr",
        ),
        minimum_image_coverage_for_ocr=_read_fraction(
            ocr.get(
                "minimum_image_coverage_for_ocr",
                defaults.ocr.minimum_image_coverage_for_ocr,
            ),
            "ocr.minimum_image_coverage_for_ocr",
        ),
        llm_ocr=llm_ocr_config,
    )
    return provider, ocr_config


def _parse_llm_config[C: LlmConfig](
    raw_config: object,
    defaults: C,
    setting_path: str,
    *,
    extra_keys: set[str] | None = None,
    global_llm: dict[str, object] | None = None,
) -> C:
    llm = {} if raw_config is None else _as_mapping(raw_config, setting_path)
    global_values = global_llm or {}
    _reject_unknown_keys(
        llm,
        set(LLM_CONFIG_KEYS) | (extra_keys or set()),
        setting_path,
    )
    try:

        def configured_value(key: str, fallback: object) -> object:
            if key in global_values:
                return global_values[key]
            return llm.get(key, fallback)

        def value_path(key: str) -> str:
            if key in global_values:
                return f"global.llm.{key}"
            return f"{setting_path}.{key}"

        api_key_value = (
            global_values["API_KEY_LLM"]
            if "API_KEY_LLM" in global_values
            else llm.get("API_KEY_LLM", defaults.api_key)
        )
        api_key_path = (
            "global.llm.API_KEY_LLM"
            if "API_KEY_LLM" in global_values
            else f"{setting_path}.API_KEY_LLM"
        )
        return replace(
            defaults,
            model=_read_nonempty_string(
                configured_value("model", defaults.model),
                value_path("model"),
            ),
            api_base=_read_optional_nonempty_string(
                configured_value("api_base", defaults.api_base),
                value_path("api_base"),
            ),
            max_output_tokens=_read_optional_positive_integer(
                configured_value("max_output_tokens", defaults.max_output_tokens),
                value_path("max_output_tokens"),
            ),
            context_window_tokens=_read_optional_positive_integer(
                configured_value(
                    "context_window_tokens", defaults.context_window_tokens
                ),
                value_path("context_window_tokens"),
            ),
            api_key=resolve_api_key(api_key_value, api_key_path),
        )
    except ValueError as error:
        raise ValueError(f"{setting_path} settings are invalid: {error}") from error


def _parse_translation(
    raw_translation: object,
    defaults: AppConfig,
    global_llm: dict[str, object] | None = None,
) -> tuple[TranslationProviderType, TranslationProviderConfig, str | None, str]:
    translation = _as_mapping(raw_translation, "translation")
    if "llm" in translation:
        _reject_unknown_keys(
            translation,
            {"llm", "provider", "source_language", "target_language"},
            "translation",
        )
        raw_llm_config = translation.get("llm")
        llm_setting_path = "translation.llm"
        extra_keys: set[str] = set()
    else:
        raw_llm_config = translation
        llm_setting_path = "translation"
        extra_keys = {"provider", "source_language", "target_language"}
    provider_config = _parse_llm_config(
        raw_llm_config,
        defaults.translation,
        llm_setting_path,
        extra_keys=extra_keys,
        global_llm=global_llm,
    )

    provider = _read_enum(
        TranslationProviderType,
        translation.get("provider", defaults.translation_provider),
        "translation.provider",
    )
    source_language_value = translation.get("source_language", defaults.source_language)
    source_language = (
        None
        if source_language_value is None
        else _read_language_tag(source_language_value, "translation.source_language")
    )
    target_language = _read_language_tag(
        translation.get("target_language", defaults.target_language),
        "translation.target_language",
    )

    return provider, provider_config, source_language, target_language


def _as_mapping(
    value: object, setting_path: str, *, allow_empty_document: bool = False
) -> dict[str, object]:
    if value is None and allow_empty_document:
        return {}
    if not isinstance(value, dict):
        raise TypeError(f"{setting_path} must be a mapping")

    untyped_mapping = cast(dict[object, object], value)
    mapping: dict[str, object] = {}
    for key, item in untyped_mapping.items():
        if not isinstance(key, str):
            raise TypeError(f"{setting_path} keys must be strings")
        mapping[key] = item
    return mapping


def _reject_unknown_keys(
    mapping: dict[str, object], allowed_keys: set[str], setting_path: str
) -> None:
    unknown_keys = sorted(set(mapping).difference(allowed_keys))
    if unknown_keys:
        unknown = ", ".join(unknown_keys)
        raise ValueError(f"unknown setting(s) in {setting_path}: {unknown}")


def _read_enum[E: Enum](enum_type: type[E], value: object, setting_path: str) -> E:
    members = tuple(dict.fromkeys(enum_type.__members__.values()))
    for member in members:
        if isinstance(value, str) and (
            value.casefold() == member.name.casefold()
            or value.casefold() == str(member.value).casefold()
        ):
            return member
        if (
            isinstance(value, int)
            and not isinstance(value, bool)
            and isinstance(member.value, int)
            and value == member.value
        ):
            return member
    choices = ", ".join(member.name.casefold() for member in members)
    raise ValueError(f"{setting_path} must be one of: {choices}")


def _read_nonempty_string(value: object, setting_path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{setting_path} must be a non-empty string")
    return value.strip()


def _read_path(value: object, setting_path: str, base_directory: Path) -> Path:
    configured_path = (
        value
        if isinstance(value, Path)
        else Path(_read_nonempty_string(value, setting_path))
    )
    if configured_path.is_absolute():
        return configured_path
    return base_directory / configured_path


def _read_boolean(value: object, setting_path: str) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"{setting_path} must be a boolean")
    return value


def _read_optional_nonempty_string(value: object, setting_path: str) -> str | None:
    if value is None:
        return None
    return _read_nonempty_string(value, setting_path)


def _read_color(value: object, setting_path: str) -> str:
    color = _read_nonempty_string(value, setting_path)
    if len(color) != 7 or not color.startswith("#"):
        raise ValueError(f"{setting_path} must be a #RRGGBB color")
    try:
        int(color[1:], 16)
    except ValueError as error:
        raise ValueError(f"{setting_path} must be a #RRGGBB color") from error
    return color


def _read_optional_positive_number(value: object, setting_path: str) -> float | None:
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{setting_path} must be a positive number or null")
    return float(value)


def _read_nonnegative_number(value: object, setting_path: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
        or value < 0
    ):
        raise ValueError(f"{setting_path} must be a non-negative number")
    return float(value)


def _read_language_tag(value: object, setting_path: str) -> str:
    language_tag = _read_nonempty_string(value, setting_path)
    if len(language_tag) > 35 or not language_tag.isascii():
        raise ValueError(
            f"{setting_path} must be an ASCII language tag of 35 chars or fewer"
        )
    return language_tag


def _read_positive_integer(value: object, setting_path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{setting_path} must be a positive integer")
    return value


def _read_optional_positive_integer(value: object, setting_path: str) -> int | None:
    if value is None:
        return None
    return _read_positive_integer(value, setting_path)


def _read_nonnegative_integer(value: object, setting_path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{setting_path} must be a non-negative integer")
    return value


def _read_fraction(value: object, setting_path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{setting_path} must be a number between 0 and 1")
    fraction = float(value)
    if not isfinite(fraction) or not 0 <= fraction <= 1:
        raise ValueError(f"{setting_path} must be a number between 0 and 1")
    return fraction
