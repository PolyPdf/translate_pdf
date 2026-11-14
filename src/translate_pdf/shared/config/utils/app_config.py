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
from ...document.model.document_type import DocumentType
from ...litellm.model.constant import LLM_CONFIG_KEYS
from ...litellm.model.llm_config import LlmConfig
from ...litellm.utils.api_key import resolve_api_key
from ..model.app_config import AppConfig
from ..model.app_config_error import AppConfigError
from ..model.constant import APP_CONFIG_FILE_NAME, APP_CONFIG_VERSION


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
            "version",
            "no_cache",
            "document",
            "paths",
            "ocr",
            "translation",
            "text2pdf",
            "API_KEY_LLM",
            "document_type",
        },
        "root",
    )

    version = root.get("version", APP_CONFIG_VERSION)
    if isinstance(version, bool) or not isinstance(version, int):
        raise TypeError("version must be an integer")
    if version != APP_CONFIG_VERSION:
        raise ValueError(f"version must be {APP_CONFIG_VERSION}")
    no_cache = _read_boolean(root.get("no_cache", defaults.no_cache), "no_cache")
    api_key_llm = resolve_api_key(root.get("API_KEY_LLM"), "API_KEY_LLM")
    document_type = _read_enum(
        DocumentType, root.get("document_type", defaults.document_type), "document_type"
    )

    document = _as_mapping(root.get("document", {}), "document")
    _reject_unknown_keys(document, {"name"}, "document")
    document_name = _read_nonempty_string(
        document.get("name", defaults.document_name), "document.name"
    )

    paths = _as_mapping(root.get("paths", {}), "paths")
    _reject_unknown_keys(paths, {"input", "output"}, "paths")
    input_directory = _read_path(
        paths.get("input", defaults.input_directory), "paths.input", base_directory
    )
    output_directory = _read_path(
        paths.get("output", defaults.output_directory), "paths.output", base_directory
    )

    ocr_provider, ocr_config = _parse_ocr(root.get("ocr", {}), defaults, api_key_llm)
    (
        translation_provider,
        translation_config,
        source_language,
        target_language,
    ) = _parse_translation(root.get("translation", {}), defaults, api_key_llm)
    text2pdf_config = _parse_text2pdf(
        root.get("text2pdf", {}),
        defaults,
        base_directory,
        translation_config,
        ocr_config.llm_ocr.model,
        api_key_llm,
    )

    return AppConfig(
        document_name=document_name,
        input_directory=input_directory,
        output_directory=output_directory,
        no_cache=no_cache,
        ocr_provider=ocr_provider,
        ocr=ocr_config,
        text2pdf=text2pdf_config,
        translation_provider=translation_provider,
        translation=translation_config,
        source_language=source_language,
        target_language=target_language,
        api_key_llm=api_key_llm,
        document_type=document_type,
    )


def _parse_text2pdf(
    raw_text2pdf: object,
    defaults: AppConfig,
    base_directory: Path,
    translation_config: TranslationProviderConfig,
    layout_model: str,
    api_key_llm: str | None,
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
            api_key_llm,
        )
        if text2pdf.get("font_selection") is not None
        else None
    )
    try:
        return Text2PdfConfig(
            llm=(
                _parse_llm_config(
                    text2pdf["llm"],
                    LlmConfig(model=layout_model),
                    "text2pdf.llm",
                    api_key_llm,
                )
                if text2pdf.get("llm") is not None
                else None
            ),
            layout=(
                _parse_llm_config(
                    text2pdf["layout"],
                    LlmConfig(model=layout_model),
                    "text2pdf.layout",
                    api_key_llm,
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
            font_selection_model=_read_optional_nonempty_string(
                text2pdf.get("font_selection_model", config.font_selection_model),
                "text2pdf.font_selection_model",
            ),
            font_selection_api_base=_read_optional_nonempty_string(
                text2pdf.get("font_selection_api_base", config.font_selection_api_base),
                "text2pdf.font_selection_api_base",
            ),
            fonts_directory=_read_path(
                text2pdf.get("fonts_directory", config.fonts_directory),
                "text2pdf.fonts_directory",
                base_directory,
            ),
        )
    except ValueError as error:
        raise ValueError(f"text2pdf settings are invalid: {error}") from error


def _parse_ocr(
    raw_ocr: object, defaults: AppConfig, api_key_llm: str | None = None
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
        "llm_ocr",
    }
    _reject_unknown_keys(ocr, allowed_keys, "ocr")

    provider = _read_enum(
        OcrProviderType, ocr.get("provider", defaults.ocr_provider), "ocr.provider"
    )
    llm_ocr_config = _parse_llm_config(
        ocr.get("llm_ocr", {}), defaults.ocr.llm_ocr, "ocr.llm_ocr", api_key_llm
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
    api_key_llm: str | None = None,
    *,
    extra_keys: set[str] | None = None,
) -> C:
    llm = _as_mapping(raw_config, setting_path)
    _reject_unknown_keys(
        llm,
        set(LLM_CONFIG_KEYS) | (extra_keys or set()),
        setting_path,
    )
    try:
        return replace(
            defaults,
            model=_read_nonempty_string(
                llm.get("model", defaults.model),
                f"{setting_path}.model",
            ),
            api_base=_read_optional_nonempty_string(
                llm.get("api_base", defaults.api_base),
                f"{setting_path}.api_base",
            ),
            max_output_tokens=_read_optional_positive_integer(
                llm.get("max_output_tokens", defaults.max_output_tokens),
                f"{setting_path}.max_output_tokens",
            ),
            context_window_tokens=_read_optional_positive_integer(
                llm.get("context_window_tokens", defaults.context_window_tokens),
                f"{setting_path}.context_window_tokens",
            ),
            api_key=resolve_api_key(
                llm.get("API_KEY_LLM", defaults.api_key or api_key_llm),
                f"{setting_path}.API_KEY_LLM",
            ),
        )
    except ValueError as error:
        raise ValueError(f"{setting_path} settings are invalid: {error}") from error


def _parse_translation(
    raw_translation: object, defaults: AppConfig, api_key_llm: str | None = None
) -> tuple[TranslationProviderType, TranslationProviderConfig, str | None, str]:
    translation = _as_mapping(raw_translation, "translation")
    provider_config = _parse_llm_config(
        translation,
        defaults.translation,
        "translation",
        api_key_llm,
        extra_keys={"provider", "source_language", "target_language"},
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
    for member in enum_type:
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
    choices = ", ".join(member.name.casefold() for member in enum_type)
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
