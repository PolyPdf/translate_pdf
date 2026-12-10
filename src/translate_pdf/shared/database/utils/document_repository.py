import hashlib
import json
import logging
from dataclasses import fields
from datetime import datetime
from math import isfinite
from pathlib import Path
from typing import cast

import pymupdf

from ....ocr2pdf.model.constant import LLM_OCR_SYSTEM_PROMPT, LLM_OCR_USER_PROMPT
from ....ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from ....ocr2pdf.model.ocr_config import OCRConfig
from ....ocr2pdf.model.ocr_provider_type import OcrProviderType
from ....ocr2pdf.utils.llm_ocr_response import build_llm_ocr_response_format
from ...config.database import open_connection
from ...image.model.constant import LLM_IMAGE_SETTINGS
from ...model.document import Document
from ...model.extraction_quality import ExtractionQuality
from ...model.page_extraction_method import PageExtractionMethod
from ..model.cached_page import CachedPage
from ..model.constant import OCR_CACHE_VERSION

logger = logging.getLogger(__name__)


def sha256_file(file_path: Path) -> bytes:
    digest = hashlib.sha256()
    with file_path.open("rb") as input_file:
        for chunk in iter(lambda: input_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.digest()


def get_pdf_page_count(file_path: Path) -> int:
    with pymupdf.open(file_path) as document:
        if document.page_count < 1:
            raise ValueError("Input PDF must contain at least one page")
        return document.page_count


def hash_ocr_configuration(provider_name: str, ocr_config: OCRConfig) -> bytes:
    config_payload: dict[str, object] = {
        field.name: getattr(ocr_config, field.name)
        for field in fields(ocr_config)
        if field.name not in {"max_workers", "llm_ocr"}
    }
    if provider_name not in {
        OcrProviderType.PYMUPDF,
        OcrProviderType.PYMUPDF4LLM,
        OcrProviderType.RAPIDOCR,
        OcrProviderType.RAPIDTESS,
    }:
        config_payload["llm_ocr"] = ocr_config.llm_ocr.public_settings
    if provider_name == OcrProviderType.LLM_OCR:
        config_payload["image_processing"] = LLM_IMAGE_SETTINGS
        config_payload["prompts"] = [LLM_OCR_SYSTEM_PROMPT, LLM_OCR_USER_PROMPT]
        config_payload["response_format"] = build_llm_ocr_response_format()
    payload = json.dumps(
        {
            "cacheVersion": OCR_CACHE_VERSION,
            "provider": provider_name,
            "config": config_payload,
        },
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).digest()


def get_or_create_document(
    file_path: Path | None,
    file_name: str,
    file_sha256: bytes,
    total_pages: int,
) -> Document:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO documents (file_name, file_path, file_sha256, total_pages)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (file_sha256) DO UPDATE SET
                file_name = EXCLUDED.file_name,
                file_path = EXCLUDED.file_path,
                total_pages = EXCLUDED.total_pages
            RETURNING id, file_name, file_path, file_sha256, total_pages,
                      created_at, updated_at
            """,
            (
                file_name,
                file_path.resolve().as_posix() if file_path is not None else None,
                file_sha256,
                total_pages,
            ),
        )
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Database did not return the stored document")
        return _document_from_row(row)


def get_document_by_sha256(file_sha256: bytes) -> Document | None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, file_name, file_path, file_sha256, total_pages,
                   created_at, updated_at
            FROM documents
            WHERE file_sha256 = %s
            """,
            (file_sha256,),
        )
        row = cursor.fetchone()
        return None if row is None else _document_from_row(row)


def load_cached_pages(
    document_id: int,
    extraction_config_sha256: bytes,
) -> dict[int, CachedPage]:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT page_number, page_content, content_sha256,
                   extraction_method, page_metadata
            FROM document_pages
            WHERE document_id = %s
              AND extraction_config_sha256 = %s
              AND extraction_status = 'COMPLETED'
              AND quality_status = 'PASSED'
              AND page_content IS NOT NULL
              AND content_sha256 IS NOT NULL
              AND extraction_method IS NOT NULL
              AND page_metadata IS NOT NULL
            ORDER BY page_number
            """,
            (document_id, extraction_config_sha256),
        )
        cached_pages: dict[int, CachedPage] = {}
        for row in cursor.fetchall():
            page_number = int(row[0])
            try:
                content = str(row[1])
                content_sha256 = bytes(row[2])
                if hashlib.sha256(content.encode("utf-8")).digest() != content_sha256:
                    raise ValueError("Stored OCR content failed its integrity check")
                metadata = _page_metadata_from_json(row[4])
                if page_number < 1 or metadata.page != page_number:
                    raise ValueError("Stored OCR metadata has an unexpected page number")
                cached_pages[page_number] = CachedPage(
                    page_content=content,
                    content_sha256=content_sha256,
                    extraction_method=PageExtractionMethod(str(row[3])),
                    metadata=metadata,
                )
            except (KeyError, TypeError, ValueError, OverflowError) as error:
                logger.warning(
                    "OCR cache ignored page: %s error_type: %s",
                    page_number,
                    type(error).__name__,
                )
        return cached_pages


def begin_page_extraction(
    document_id: int,
    page_number: int,
    extraction_config_sha256: bytes,
) -> None:
    begin_page_extractions(document_id, [page_number], extraction_config_sha256)


def begin_page_extractions(
    document_id: int,
    page_numbers: list[int],
    extraction_config_sha256: bytes,
) -> None:
    if not page_numbers:
        return
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO document_pages (
                document_id,
                page_number,
                extraction_status,
                quality_status,
                extraction_config_sha256,
                attempts,
                started_at
            )
            SELECT %s, page_number, 'PROCESSING', 'UNKNOWN', %s, 1, CURRENT_TIMESTAMP
            FROM unnest(%s::integer[]) AS requested(page_number)
            ON CONFLICT (document_id, page_number) DO UPDATE SET
                page_content = NULL,
                content_sha256 = NULL,
                extraction_method = NULL,
                page_metadata = NULL,
                extraction_config_sha256 = EXCLUDED.extraction_config_sha256,
                extraction_status = 'PROCESSING',
                quality_status = 'UNKNOWN',
                error_message = NULL,
                attempts = document_pages.attempts + 1,
                started_at = CURRENT_TIMESTAMP,
                extracted_at = NULL
            """,
            (document_id, extraction_config_sha256, page_numbers),
        )


def save_page_extraction(
    document_id: int,
    page_number: int,
    page_content: str,
    extraction_config_sha256: bytes,
    extraction_method: PageExtractionMethod,
    quality_status: ExtractionQuality,
    metadata: PageMetadata,
) -> None:
    content_sha256 = hashlib.sha256(page_content.encode("utf-8")).digest()
    page_metadata = json.dumps(_page_metadata_to_dict(metadata), ensure_ascii=False)
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE document_pages
            SET page_content = %s,
                content_sha256 = %s,
                extraction_method = %s,
                extraction_config_sha256 = %s,
                page_metadata = %s::jsonb,
                extraction_status = 'COMPLETED',
                quality_status = %s,
                error_message = NULL,
                extracted_at = CURRENT_TIMESTAMP
            WHERE document_id = %s AND page_number = %s
            """,
            (
                page_content,
                content_sha256,
                extraction_method.value,
                extraction_config_sha256,
                page_metadata,
                quality_status.value,
                document_id,
                page_number,
            ),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("OCR page was not registered before saving")


def fail_page_extractions(
    document_id: int,
    error_type: str,
) -> None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE document_pages
            SET extraction_status = 'FAILED',
                quality_status = 'FAILED',
                error_message = %s
            WHERE document_id = %s
              AND extraction_status = 'PROCESSING'
            """,
            (error_type[:1000], document_id),
        )


def _document_from_row(row: object) -> Document:
    values = cast(tuple[object, ...], row)
    if len(values) != 7:
        raise RuntimeError("Database returned an incomplete document record")
    return Document(
        id=_as_int(values[0]),
        file_name=str(values[1]),
        file_path=str(values[2]) if values[2] is not None else None,
        file_sha256=_as_bytes(values[3]),
        total_pages=_as_int(values[4]),
        created_at=cast(datetime, values[5]),
        updated_at=cast(datetime, values[6]),
    )


def _page_metadata_to_dict(page: PageMetadata) -> dict[str, object]:
    return {
        "page": page.page,
        "text": [
            {
                "text": span.text,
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


def _page_metadata_from_json(value: object) -> PageMetadata:
    data = _as_dict(value)
    page_number = _as_int(data["page"])
    raw_spans = data["text"]
    if not isinstance(raw_spans, list):
        raise TypeError("Stored OCR page metadata has an invalid text list")
    spans: list[TextMetadata] = []
    for raw_span in raw_spans:
        span = _as_dict(raw_span)
        bounding_box = _as_dict(span["boundingBox"])
        font_family = span["fontFamily"]
        font_size = span["fontSize"]
        text = span["text"]
        if not isinstance(text, str) or not isinstance(font_size, str) or (
            font_family is not None and not isinstance(font_family, str)
        ):
            raise TypeError("Stored OCR text or font metadata is invalid")
        spans.append(
            TextMetadata(
                text=text,
                font_family=font_family,
                font_size=font_size,
                bounding_box=BoundingBox(
                    x=_as_float(bounding_box["x"]),
                    y=_as_float(bounding_box["y"]),
                    width=_as_float(bounding_box["width"]),
                    height=_as_float(bounding_box["height"]),
                ),
            )
        )
    return PageMetadata(page=page_number, text=spans)


def _as_dict(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError("Stored OCR page metadata is invalid")
    return cast(dict[str, object], value)


def _as_int(value: object) -> int:
    if isinstance(value, bool):
        raise TypeError("Stored database integer has an invalid type")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return int(value)
    raise TypeError("Stored database integer has an invalid type")


def _as_bytes(value: object) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, memoryview):
        return value.tobytes()
    raise TypeError("Stored database hash has an invalid type")


def _as_float(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int, str)):
        raise TypeError("Stored OCR coordinate has an invalid type")
    number = float(value)
    if not isfinite(number):
        raise ValueError("Stored OCR coordinate must be finite")
    return number
