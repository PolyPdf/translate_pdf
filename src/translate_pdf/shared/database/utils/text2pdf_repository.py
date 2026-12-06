import hashlib
import json
from typing import cast

from psycopg2.errors import UndefinedTable

from ...config.database import open_connection
from ..model.cached_pdf import CachedPdf


def get_cached_pdf(cache_key: str) -> CachedPdf | None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT pdf_content, pdf_sha256, page_count
            FROM text2pdf_cache WHERE cache_key = %s
            """,
            (bytes.fromhex(cache_key),),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return CachedPdf(
            content=bytes(row[0]), sha256=bytes(row[1]), page_count=int(row[2])
        )


def save_cached_pdf(
    cache_key: str,
    run_id: int,
    settings: dict[str, object],
    content: bytes,
    page_count: int,
) -> None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO text2pdf_cache (
                cache_key, run_id, settings, pdf_content, pdf_sha256, page_count
            ) VALUES (%s, %s, %s::jsonb, %s, %s, %s)
            ON CONFLICT (cache_key) DO UPDATE SET
                run_id = EXCLUDED.run_id,
                settings = EXCLUDED.settings,
                pdf_content = EXCLUDED.pdf_content,
                pdf_sha256 = EXCLUDED.pdf_sha256,
                page_count = EXCLUDED.page_count,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                bytes.fromhex(cache_key),
                run_id,
                json.dumps(settings),
                content,
                hashlib.sha256(content).digest(),
                page_count,
            ),
        )


def get_cached_text2pdf_layout(cache_key: bytes) -> dict[str, object] | None:
    try:
        with open_connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT response FROM text2pdf_layout_cache WHERE cache_key = %s",
                (cache_key,),
            )
            row = cursor.fetchone()
    except UndefinedTable as error:
        raise RuntimeError(
            "Text-to-PDF layout cache schema is missing; run database/01_schema.sql."
        ) from error
    if row is None:
        return None
    response: object = row[0]
    if not isinstance(response, dict) or not all(
        isinstance(key, str) for key in response
    ):
        return None
    return cast(dict[str, object], response)


def save_cached_text2pdf_layout(
    cache_key: bytes, response: dict[str, object]
) -> dict[str, object]:
    try:
        with open_connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO text2pdf_layout_cache (cache_key, response)
                VALUES (%s, %s::jsonb)
                ON CONFLICT (cache_key) DO NOTHING
                """,
                (cache_key, json.dumps(response, ensure_ascii=False)),
            )
            cursor.execute(
                "SELECT response FROM text2pdf_layout_cache WHERE cache_key = %s",
                (cache_key,),
            )
            row = cursor.fetchone()
    except UndefinedTable as error:
        raise RuntimeError(
            "Text-to-PDF layout cache schema is missing; run database/01_schema.sql."
        ) from error
    if row is None:
        raise RuntimeError("Persisted text-to-PDF layout cache entry was not found")
    stored_response: object = row[0]
    if not isinstance(stored_response, dict) or not all(
        isinstance(key, str) for key in stored_response
    ):
        raise TypeError("Persisted text-to-PDF layout cache entry is invalid")
    return cast(dict[str, object], stored_response)


def save_text2pdf_page_plan(
    run_id: int, page_number: int, plan: dict[str, object]
) -> None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO text2pdf_page_plans (run_id, page_number, plan)
            VALUES (%s, %s, %s::jsonb)
            ON CONFLICT (run_id, page_number) DO UPDATE SET
                plan = EXCLUDED.plan,
                updated_at = CURRENT_TIMESTAMP
            """,
            (run_id, page_number, json.dumps(plan, ensure_ascii=False)),
        )
