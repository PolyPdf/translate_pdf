from pathlib import Path

import pytest

from translate_pdf.ocr2pdf.model.metadata import (
    BoundingBox,
    PageMetadata,
    TextMetadata,
    TextSpan,
)
from translate_pdf.ocr2pdf.utils import metadata as ocr_metadata
from translate_pdf.shared.litellm.utils.token_usage import empty_token_usage
from translate_pdf.translate.model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
)
from translate_pdf.translate.utils import metadata as translation_metadata

OCR_PAGE = PageMetadata(
    page=1,
    text=[TextMetadata("text", "untitled", "9px", BoundingBox(1, 2, 3, 4))],
)
OCR_JSON: dict[str, object] = {
    "documentId": 2,
    "ocr_provider": "mock",
    "durationSeconds": 0.25,
    "success": True,
    "neededOcr": False,
    "status": "OK",
    "errorList": [],
    "artifacts": ["file.pdf"],
    "tokenUsage": empty_token_usage(),
    "lowConfidencePages": [],
    "data": [
        {
            "page": 1,
            "text": [
                {
                    "text": "text",
                    "fontFamily": "untitled",
                    "fontSize": "9px",
                    "boundingBox": {"x": 1, "y": 2, "width": 3, "height": 4},
                }
            ],
        }
    ],
}
TRANSLATION_JSON: dict[str, object] = {
    "model": "mock",
    "sourceLanguage": "en",
    "targetLanguage": "fr",
    "durationSeconds": 1.0,
    "success": True,
    "status": "OK",
    "errorList": [],
    "artifacts": [],
    "tokenUsage": empty_token_usage(),
    "cachedPages": 0,
    "translatedPages": 1,
    "data": [
        {
            "page": 1,
            "text": [
                {
                    "translation": {"sourceText": "hi", "translation": "salut", "warning": None},
                    "fontFamily": None,
                    "fontSize": "9px",
                    "boundingBox": {"x": 1, "y": 2, "width": 3, "height": 4},
                }
            ],
        }
    ],
}


def test_ocr_metadata_builds_serializes_and_deserializes(tmp_path: Path) -> None:
    span: TextSpan = {"text": "hi", "font": "Untitled", "size": 9, "bbox": (1, 2, 4, 6)}
    assert ocr_metadata.extract_text_metadata([span, {**span, "text": ""}]) == [
        ocr_metadata.build_text_metadata(span)
    ]
    assert ocr_metadata.build_text_metadata(span).font_family is None
    assert ocr_metadata.build_text_metadata({**span, "font": "Arial"}).font_family == "Arial"
    assert ocr_metadata.build_text_metadata({**span, "font": ""}).font_family is None
    assert ocr_metadata.serialize_text_metadata(OCR_PAGE.text[0])["text"] == "text"
    path, written = ocr_metadata.write_ocr_metadata(
        tmp_path,
        10,
        2,
        [Path("input.pdf")],
        [OCR_PAGE],
        "mock",
        0.5,
        False,
        True,
        "OK",
        [],
        empty_token_usage(),
        write_artifact=False,
    )
    assert path.name == "ocr2pdf.json"
    assert written.artifacts == ["input.pdf"]
    assert written.run_id == 10
    serialized = ocr_metadata.serialize_ocr_metadata(written)
    assert ocr_metadata.deserialize_ocr_metadata(serialized, 10) == written
    assert ocr_metadata.deserialize_ocr_metadata(OCR_JSON, 7).run_id == 7


def test_ocr_metadata_rejects_malformed_values() -> None:
    invalid_values = [
        None,
        {**OCR_JSON, "data": None},
        {**OCR_JSON, "artifacts": [1]},
        {**OCR_JSON, "errorList": [1]},
        {**OCR_JSON, "lowConfidencePages": None},
        {**OCR_JSON, "documentId": True},
        {**OCR_JSON, "ocr_provider": 1},
        {**OCR_JSON, "durationSeconds": True},
        {**OCR_JSON, "success": 1},
        {**OCR_JSON, "neededOcr": 1},
        {**OCR_JSON, "status": 1},
        {**OCR_JSON, "tokenUsage": []},
        {**OCR_JSON, "data": [None]},
        {**OCR_JSON, "data": [{"page": 1, "text": None}]},
        {**OCR_JSON, "data": [{"page": True, "text": []}]},
        {**OCR_JSON, "data": [{"page": 1, "text": [None]}]},
        {**OCR_JSON, "data": [{"page": 1, "text": [{"boundingBox": []}]}]},
        {**OCR_JSON, "data": [{"page": 1, "text": [{"fontFamily": 1}]}]},
        {**OCR_JSON, "data": [{"page": 1, "text": [{"text": 1}]}]},
        {**OCR_JSON, "data": [{"page": 1, "text": [{"text": "a", "fontSize": 1}]}]},
    ]
    for value in invalid_values:
        with pytest.raises(TypeError):
            ocr_metadata.deserialize_ocr_metadata(value, 1)

    malformed_font = {
        **OCR_JSON,
        "data": [
            {
                "page": 1,
                "text": [
                    {
                        "text": "text",
                        "fontFamily": 12,
                        "fontSize": "9px",
                        "boundingBox": {"x": 1, "y": 2, "width": 3, "height": 4},
                    }
                ],
            }
        ],
    }
    with pytest.raises(TypeError, match="font family"):
        ocr_metadata.deserialize_ocr_metadata(malformed_font, 1)


def test_translation_metadata_builds_round_trip_and_writes_without_artifact(tmp_path: Path) -> None:
    page = TranslatedPageMetadata(
        1,
        [
            TranslatedTextMetadata(
                TextTranslationMetadata("hi", "salut", warning="review"),
                "Serif",
                "9px",
                BoundingBox(1, 2, 3, 4),
            )
        ],
    )
    assert translation_metadata.get_translation_path(tmp_path).as_posix().endswith(
        "artifacts/translation/translation.json"
    )
    result = translation_metadata.write_translation_metadata(
        tmp_path / "output.pdf",
        "mock",
        "en",
        "fr",
        1.0,
        0,
        1,
        [page],
        write_artifact=False,
        token_usage=empty_token_usage(),
    )
    assert result.artifacts == []
    assert translation_metadata.deserialize_translation_metadata(
        translation_metadata.serialize_translation_metadata(result)
    ) == result
    assert translation_metadata.deserialize_translation_metadata(TRANSLATION_JSON).data[0] == page.__class__(
        1,
        [TranslatedTextMetadata(TextTranslationMetadata("hi", "salut"), None, "9px", BoundingBox(1, 2, 3, 4))],
    )
    exported_path = tmp_path / "artifacts" / "translation.json"
    translation_metadata.write_translation_metadata(
        exported_path,
        "mock",
        "en",
        "fr",
        1.0,
        0,
        1,
        [page],
        write_artifact=True,
        token_usage=empty_token_usage(),
    )
    assert exported_path.is_file()


def test_translation_metadata_rejects_malformed_values() -> None:
    invalid_values = [
        None,
        {**TRANSLATION_JSON, "data": None},
        {**TRANSLATION_JSON, "artifacts": [False]},
        {**TRANSLATION_JSON, "errorList": [False]},
        {**TRANSLATION_JSON, "model": 1},
        {**TRANSLATION_JSON, "durationSeconds": True},
        {**TRANSLATION_JSON, "success": "true"},
        {**TRANSLATION_JSON, "cachedPages": True},
        {**TRANSLATION_JSON, "translatedPages": "1"},
        {**TRANSLATION_JSON, "tokenUsage": []},
        {**TRANSLATION_JSON, "data": [None]},
        {**TRANSLATION_JSON, "data": [{"page": 1, "text": None}]},
        {**TRANSLATION_JSON, "data": [{"page": 1, "text": [None]}]},
        {**TRANSLATION_JSON, "data": [{"page": 1, "text": [{"translation": None}]}]},
        {**TRANSLATION_JSON, "data": [{"page": 1, "text": [{"translation": {"sourceText": 1}}]}]},
        {**TRANSLATION_JSON, "data": [{"page": 1, "text": [{"translation": {"warning": 1}}]}]},
        {**TRANSLATION_JSON, "data": [{"page": 1, "text": [{"fontFamily": 1}]}]},
        {**TRANSLATION_JSON, "data": [{"page": 1, "text": [{"fontSize": 1}]}]},
        {**TRANSLATION_JSON, "data": [{"page": 1, "text": [{"boundingBox": None}]}]},
        {**TRANSLATION_JSON, "data": [{"page": 1, "text": [{"boundingBox": {"x": True}}]}]},
    ]
    for value in invalid_values:
        with pytest.raises(TypeError):
            translation_metadata.deserialize_translation_metadata(value)

    malformed_font = {
        **TRANSLATION_JSON,
        "data": [
            {
                "page": 1,
                "text": [
                    {
                        "translation": {
                            "sourceText": "hi",
                            "translation": "salut",
                            "warning": None,
                        },
                        "fontFamily": 7,
                        "fontSize": "9px",
                        "boundingBox": {"x": 1, "y": 2, "width": 3, "height": 4},
                    }
                ],
            }
        ],
    }
    with pytest.raises(TypeError, match="font family"):
        translation_metadata.deserialize_translation_metadata(malformed_font)

    malformed_warning = {
        **TRANSLATION_JSON,
        "data": [
            {
                "page": 1,
                "text": [
                    {
                        "translation": {
                            "sourceText": "hi",
                            "translation": "salut",
                            "warning": 1,
                        },
                        "fontFamily": None,
                        "fontSize": "9px",
                        "boundingBox": {"x": 1, "y": 2, "width": 3, "height": 4},
                    }
                ],
            }
        ],
    }
    with pytest.raises(TypeError, match="warning"):
        translation_metadata.deserialize_translation_metadata(malformed_warning)
