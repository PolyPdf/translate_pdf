import json
from pathlib import Path

from ...ocr2pdf.model.constant import STEP_FILE_NAME as OCR_METADATA_FILE_NAME
from ...ocr2pdf.model.metadata import Ocr2PdfMetadata
from ..model.constant import TRANSLATION_FEATURE_NAME, TRANSLATION_FILE_NAME
from ..model.metadata import (
    TranslatedPageMetadata,
    TranslationMetadata,
)


def get_translation_path(ocr_step: Ocr2PdfMetadata) -> Path:
    ocr_json = next(
        (
            Path(artifact)
            for artifact in ocr_step.artifacts
            if Path(artifact).name == OCR_METADATA_FILE_NAME
        ),
        None,
    )
    if ocr_json is None:
        raise ValueError("OCR result does not include an ocr2pdf.json artifact")
    return ocr_json.parent.parent / TRANSLATION_FEATURE_NAME / TRANSLATION_FILE_NAME


def write_translation_metadata(
    output_file: Path,
    model: str,
    source_language: str,
    target_language: str,
    duration_seconds: float,
    cached_pages: int,
    translated_pages: int,
    pages: list[TranslatedPageMetadata],
) -> TranslationMetadata:
    result = TranslationMetadata(
        model=model,
        source_language=source_language,
        target_language=target_language,
        duration_seconds=duration_seconds,
        success=True,
        status="OK",
        error_list=[],
        artifacts=[output_file.as_posix()],
        cached_pages=cached_pages,
        translated_pages=translated_pages,
        data=pages,
    )
    payload = {
        "model": result.model,
        "sourceLanguage": result.source_language,
        "targetLanguage": result.target_language,
        "durationSeconds": result.duration_seconds,
        "success": result.success,
        "status": result.status,
        "errorList": result.error_list,
        "artifacts": result.artifacts,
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
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return result
