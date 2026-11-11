import hashlib
import json
from datetime import datetime
from decimal import Decimal
from typing import cast

from ....ocr2pdf.model.metadata import PageMetadata
from ....translate.model.metadata import TranslatedPageMetadata
from ...config.database import open_connection
from ...model.extraction_quality import ExtractionQuality
from ...model.processing_status import ProcessingStatus
from ...model.translation import Translation, TranslationSpan
from ..model.translation_key import TranslationKey
from ..model.translation_page_source import TranslationPageSource


def hash_translation_source(page: PageMetadata) -> bytes:
    source = json.dumps(
        [span.text for span in page.text],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(source.encode("utf-8")).digest()


def get_target_language_id(language_tag: str) -> int:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT id FROM languages WHERE language_tag = %s",
            (language_tag,),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError(f"Target language is not registered: {language_tag}")
        return int(row[0])


def get_translation_page_sources(document_id: int) -> dict[int, TranslationPageSource]:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, page_number, extraction_status, quality_status
            FROM document_pages
            WHERE document_id = %s
            ORDER BY page_number
            """,
            (document_id,),
        )
        return {
            int(row[1]): TranslationPageSource(
                id=int(row[0]),
                page_number=int(row[1]),
                extraction_status=ProcessingStatus(str(row[2])),
                quality_status=ExtractionQuality(str(row[3])),
            )
            for row in cursor.fetchall()
        }


def get_completed_translation(key: TranslationKey) -> Translation | None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, page_id, language_id, source_language, source_sha256,
                   llm_model, prompt_version, translated_content,
                   span_translations, confidence, status, attempts,
                   error_message, started_at, completed_at, created_at, updated_at,
                   provider_sha256
            FROM translations
            WHERE page_id = %s
              AND language_id = %s
              AND source_language = %s
              AND source_sha256 = %s
              AND provider_sha256 = %s
              AND llm_model = %s
              AND prompt_version = %s
              AND status = 'COMPLETED'
              AND translated_content IS NOT NULL
              AND span_translations IS NOT NULL
            """,
            _key_values(key),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        span_translations = _parse_span_translations(row[8])
        if span_translations is None:
            return None
        return Translation(
            id=int(row[0]),
            page_id=int(row[1]),
            language_id=int(row[2]),
            source_language=str(row[3]),
            source_sha256=bytes(row[4]),
            provider_sha256=bytes(row[17]),
            llm_model=str(row[5]),
            prompt_version=str(row[6]),
            translated_content=str(row[7]),
            span_translations=span_translations,
            confidence=cast(Decimal | None, row[9]),
            status=ProcessingStatus(str(row[10])),
            attempts=int(row[11]),
            error_message=str(row[12]) if row[12] is not None else None,
            started_at=cast(datetime | None, row[13]),
            completed_at=cast(datetime | None, row[14]),
            created_at=cast(datetime, row[15]),
            updated_at=cast(datetime, row[16]),
        )


def begin_translation(key: TranslationKey) -> None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO translations (
                page_id,
                language_id,
                source_language,
                source_sha256,
                provider_sha256,
                llm_model,
                prompt_version,
                status,
                attempts,
                started_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'PROCESSING', 1, CURRENT_TIMESTAMP)
            ON CONFLICT (
                page_id,
                language_id,
                source_language,
                source_sha256,
                provider_sha256,
                llm_model,
                prompt_version
            ) DO UPDATE SET
                translated_content = NULL,
                span_translations = NULL,
                confidence = NULL,
                status = 'PROCESSING',
                attempts = translations.attempts + 1,
                error_message = NULL,
                started_at = CURRENT_TIMESTAMP,
                completed_at = NULL
            """,
            _key_values(key),
        )


def save_translation(key: TranslationKey, page: TranslatedPageMetadata) -> None:
    span_translations: list[TranslationSpan] = [
        {
            "index": index,
            "translation": span.translation.translation,
            "warning": span.translation.warning,
        }
        for index, span in enumerate(page.text)
    ]
    translated_content = "\n".join(
        span.translation.translation for span in page.text
    )
    payload = json.dumps(span_translations, ensure_ascii=False)
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE translations
            SET translated_content = %s,
                span_translations = %s::jsonb,
                status = 'COMPLETED',
                confidence = NULL,
                error_message = NULL,
                completed_at = CURRENT_TIMESTAMP
            WHERE page_id = %s
              AND language_id = %s
              AND source_language = %s
              AND source_sha256 = %s
              AND provider_sha256 = %s
              AND llm_model = %s
              AND prompt_version = %s
            """,
            (translated_content, payload, *_key_values(key)),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("Translation was not registered before saving")


def fail_translation(key: TranslationKey, error_message: str) -> None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE translations
            SET status = 'FAILED',
                error_message = %s,
                completed_at = CURRENT_TIMESTAMP
            WHERE page_id = %s
              AND language_id = %s
              AND source_language = %s
              AND source_sha256 = %s
              AND provider_sha256 = %s
              AND llm_model = %s
              AND prompt_version = %s
            """,
            (error_message[:1000], *_key_values(key)),
        )


def _key_values(
    key: TranslationKey,
) -> tuple[int, int, str, bytes, bytes, str, str]:
    return (
        key.page_id,
        key.language_id,
        key.source_language,
        key.source_sha256,
        key.provider_sha256,
        key.llm_model,
        key.prompt_version,
    )


def _parse_span_translations(value: object) -> list[TranslationSpan] | None:
    if not isinstance(value, list):
        return None
    spans: list[TranslationSpan] = []
    for item in value:
        if not isinstance(item, dict):
            return None
        raw_index = item.get("index")
        raw_translation = item.get("translation")
        raw_warning = item.get("warning")
        if (
            not isinstance(raw_index, int)
            or isinstance(raw_index, bool)
            or not isinstance(raw_translation, str)
            or (raw_warning is not None and not isinstance(raw_warning, str))
        ):
            return None
        spans.append(
            {
                "index": raw_index,
                "translation": raw_translation,
                "warning": raw_warning,
            }
        )
    return spans
