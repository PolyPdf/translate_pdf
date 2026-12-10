import json
from pathlib import Path
from typing import cast

from ...config.database import open_connection
from ...litellm.model.token_usage import TokenUsage
from ...litellm.utils.token_usage import empty_token_usage, parse_token_usage
from ...write_run_metadata.model.run_metadata import StepRun


def create_processing_run(
    document_id: int,
    run_path: Path | None,
    app_config: dict[str, object] | None = None,
) -> int:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO processing_runs (document_id, run_path, app_config)
            VALUES (%s, %s, %s::jsonb)
            RETURNING id
            """,
            (
                document_id,
                run_path.resolve().as_posix() if run_path is not None else None,
                json.dumps(app_config or {}, ensure_ascii=False),
            ),
        )
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Database did not return the processing run")
        return int(row[0])


def get_processing_run_path(run_id: int) -> Path:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT run_path FROM processing_runs WHERE id = %s",
            (run_id,),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError(f"Processing run is not registered: {run_id}")
        if row[0] is None:
            raise ValueError(f"Processing run path is not available: {run_id}")
        return Path(str(row[0]))


def get_processing_run_app_config(run_id: int) -> dict[str, object]:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT app_config FROM processing_runs WHERE id = %s",
            (run_id,),
        )
        row = cursor.fetchone()
        if row is None or not isinstance(row[0], dict):
            raise ValueError(f"Processing run config is not available: {run_id}")
        return cast(dict[str, object], row[0])


def get_processing_run_document_path(run_id: int) -> Path:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT documents.file_path
            FROM processing_runs
            JOIN documents ON documents.id = processing_runs.document_id
            WHERE processing_runs.id = %s
            """,
            (run_id,),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError(f"Processing run document is not registered: {run_id}")
        if row[0] is None:
            raise ValueError(f"Processing run source path is not available: {run_id}")
        return Path(str(row[0]))


def save_processing_run_step(
    run_id: int,
    step: str,
    success: bool,
    status: str,
    error_list: list[str],
    artifacts: list[str],
    *,
    duration_seconds: float | None = None,
    cached_pages: int | None = None,
    translated_pages: int | None = None,
    token_usage: TokenUsage | None = None,
    result: object | None = None,
) -> None:
    serialized_result = (
        json.dumps(result, ensure_ascii=False) if result is not None else None
    )
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO processing_run_steps (
                run_id,
                step_name,
                duration_seconds,
                cached_pages,
                translated_pages,
                success,
                status,
                error_list,
                artifacts,
                token_usage,
                result
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
            ON CONFLICT (run_id, step_name) DO UPDATE SET
                duration_seconds = EXCLUDED.duration_seconds,
                cached_pages = EXCLUDED.cached_pages,
                translated_pages = EXCLUDED.translated_pages,
                success = EXCLUDED.success,
                status = EXCLUDED.status,
                error_list = EXCLUDED.error_list,
                artifacts = EXCLUDED.artifacts,
                token_usage = EXCLUDED.token_usage,
                result = EXCLUDED.result
            """,
            (
                run_id,
                step,
                duration_seconds,
                cached_pages,
                translated_pages,
                success,
                status,
                error_list,
                artifacts,
                json.dumps(token_usage or empty_token_usage()),
                serialized_result,
            ),
        )


def get_processing_run_step_result(run_id: int, step: str) -> object:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT result
            FROM processing_run_steps
            WHERE run_id = %s AND step_name = %s
            """,
            (run_id, step),
        )
        row = cursor.fetchone()
        if row is None or row[0] is None:
            raise ValueError(f"Processing run step is not available: {step}")
        return row[0]


def get_processing_run_steps(run_id: int) -> list[StepRun]:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT step_name, duration_seconds, cached_pages, translated_pages,
                   success, status, error_list, artifacts, token_usage
            FROM processing_run_steps
            WHERE run_id = %s
            ORDER BY id
            """,
            (run_id,),
        )
        steps: list[StepRun] = []
        for row in cursor.fetchall():
            step: StepRun = {
                "step": str(row[0]),
                "success": bool(row[4]),
                "status": str(row[5]),
                "errorList": _as_text_list(row[6]),
                "artifacts": _as_text_list(row[7]),
                "tokenUsage": parse_token_usage(row[8]),
            }
            if row[1] is not None:
                step["durationSeconds"] = float(cast(float, row[1]))
            if row[2] is not None:
                step["cachedPages"] = int(row[2])
            if row[3] is not None:
                step["translatedPages"] = int(row[3])
            steps.append(step)
        return steps


def _as_text_list(value: object) -> list[str]:
    if not isinstance(value, list) or not all(
        isinstance(item, str) for item in value
    ):
        raise TypeError("Stored processing run text list is invalid")
    return cast(list[str], value)
