import json
from pathlib import Path
from typing import cast

from ...ocr2pdf.model.metadata import BoundingBox
from ...shared.litellm.model.token_usage import TokenUsage
from ...shared.litellm.utils.token_usage import parse_token_usage
from ...shared.output.model.constant import ARTIFACTS_DIRECTORY
from ..model.constant import TRANSLATION_FEATURE_NAME, TRANSLATION_FILE_NAME
from ..model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
    TranslationMetadata,
)


def get_translation_path(run_path: Path) -> Path:
    return (
        run_path
        / ARTIFACTS_DIRECTORY
        / TRANSLATION_FEATURE_NAME
        / TRANSLATION_FILE_NAME
    )


def write_translation_metadata(
    output_file: Path,
    model: str,
    source_language: str,
    target_language: str,
    duration_seconds: float,
    cached_pages: int,
    translated_pages: int,
    pages: list[TranslatedPageMetadata],
    *,
    write_artifact: bool = True,
    token_usage: TokenUsage,
) -> TranslationMetadata:
    result = TranslationMetadata(
        model=model,
        source_language=source_language,
        target_language=target_language,
        duration_seconds=duration_seconds,
        success=True,
        status="OK",
        error_list=[],
        artifacts=[output_file.as_posix()] if write_artifact else [],
        token_usage=token_usage,
        cached_pages=cached_pages,
        translated_pages=translated_pages,
        data=pages,
    )
    if write_artifact:
        payload = serialize_translation_metadata(result)
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return result


def serialize_translation_metadata(
    result: TranslationMetadata,
) -> dict[str, object]:
    return {
        "model": result.model,
        "sourceLanguage": result.source_language,
        "targetLanguage": result.target_language,
        "durationSeconds": result.duration_seconds,
        "success": result.success,
        "status": result.status,
        "errorList": result.error_list,
        "artifacts": result.artifacts,
        "tokenUsage": result.token_usage,
        "cachedPages": result.cached_pages,
        "translatedPages": result.translated_pages,
        "data": [
            {
                "page": page.page,
                "text": [
                    {
                        "translation": {
                            "sourceText": span.translation.source_text,
                            "translation": span.translation.translation,
                            "warning": span.translation.warning,
                        },
                        "fontFamily": span.font_family,
                        "fontSize": span.font_size,
                        "boundingBox": {
                            "x": span.bounding_box.x,
                            "y": span.bounding_box.y,
                            "width": span.bounding_box.width,
                            "height": span.bounding_box.height,
                        },
                    }
                    for span in page.text
                ],
            }
            for page in result.data
        ],
    }


def deserialize_translation_metadata(value: object) -> TranslationMetadata:
    metadata = _as_metadata_dict(value)
    raw_pages = metadata.get("data")
    raw_artifacts = metadata.get("artifacts")
    raw_errors = metadata.get("errorList")
    if not isinstance(raw_pages, list):
        raise TypeError("Stored translation run has an invalid page list")
    if not isinstance(raw_artifacts, list) or not all(
        isinstance(artifact, str) for artifact in raw_artifacts
    ):
        raise TypeError("Stored translation run has an invalid artifact list")
    if not isinstance(raw_errors, list) or not all(
        isinstance(error, str) for error in raw_errors
    ):
        raise TypeError("Stored translation run has an invalid error list")
    return TranslationMetadata(
        model=_as_metadata_string(metadata.get("model")),
        source_language=_as_metadata_string(metadata.get("sourceLanguage")),
        target_language=_as_metadata_string(metadata.get("targetLanguage")),
        duration_seconds=_as_metadata_number(metadata.get("durationSeconds")),
        success=_as_metadata_boolean(metadata.get("success")),
        status=_as_metadata_string(metadata.get("status")),
        error_list=cast(list[str], raw_errors),
        artifacts=cast(list[str], raw_artifacts),
        token_usage=parse_token_usage(metadata.get("tokenUsage")),
        cached_pages=_as_metadata_integer(metadata.get("cachedPages")),
        translated_pages=_as_metadata_integer(metadata.get("translatedPages")),
        data=[_deserialize_translation_page(page) for page in raw_pages],
    )


def _deserialize_translation_page(value: object) -> TranslatedPageMetadata:
    page = _as_metadata_dict(value)
    raw_text = page.get("text")
    if not isinstance(raw_text, list):
        raise TypeError("Stored translation page has an invalid text list")
    return TranslatedPageMetadata(
        page=_as_metadata_integer(page.get("page")),
        text=[_deserialize_translated_text(span) for span in raw_text],
    )


def _deserialize_translated_text(value: object) -> TranslatedTextMetadata:
    span = _as_metadata_dict(value)
    translation = _as_metadata_dict(span.get("translation"))
    bounding_box = _as_metadata_dict(span.get("boundingBox"))
    font_family = span.get("fontFamily")
    warning = translation.get("warning")
    if font_family is not None and not isinstance(font_family, str):
        raise TypeError("Stored translation font family has an invalid type")
    if warning is not None and not isinstance(warning, str):
        raise TypeError("Stored translation warning has an invalid type")
    return TranslatedTextMetadata(
        translation=TextTranslationMetadata(
            source_text=_as_metadata_string(translation.get("sourceText")),
            translation=_as_metadata_string(translation.get("translation")),
            warning=warning,
        ),
        font_family=font_family,
        font_size=_as_metadata_string(span.get("fontSize")),
        bounding_box=BoundingBox(
            x=_as_metadata_number(bounding_box.get("x")),
            y=_as_metadata_number(bounding_box.get("y")),
            width=_as_metadata_number(bounding_box.get("width")),
            height=_as_metadata_number(bounding_box.get("height")),
        ),
    )


def _as_metadata_dict(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError("Stored translation metadata is invalid")
    return cast(dict[str, object], value)


def _as_metadata_string(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("Stored translation text value has an invalid type")
    return value


def _as_metadata_integer(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError("Stored translation integer has an invalid type")
    return value


def _as_metadata_number(value: object) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise TypeError("Stored translation number has an invalid type")
    return float(value)


def _as_metadata_boolean(value: object) -> bool:
    if not isinstance(value, bool):
        raise TypeError("Stored translation boolean has an invalid type")
    return value
