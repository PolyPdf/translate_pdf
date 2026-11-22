import hashlib
import json
from collections.abc import Iterator
from dataclasses import asdict
from math import isfinite

from psycopg2.errors import UndefinedColumn, UndefinedTable

from translate_pdf.shared.config.database import open_connection
from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf

from ..model.attempt_result import AttemptResult
from ..model.benchmark_case import BenchmarkCase
from ..model.comparison_entry import ComparisonEntry
from ..model.setup_error import End2EndSetupError
from .corpus import case_definition, mapping


def verify_benchmark_schema() -> None:
    try:
        with open_connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                """SELECT c.input_pdf, a.pdf_content, s.comparison_pdf, s.comparison_page_count
                   FROM end2end_suites s
                   JOIN end2end_attempts a ON a.suite_id = s.id
                   JOIN end2end_cases c ON c.id = a.case_id
                   LIMIT 0"""
            )
    except (UndefinedTable, UndefinedColumn) as error:
        raise End2EndSetupError(
            "Benchmark schema is missing or incomplete. Apply database migrations 08 through 10 with DEV_MODE=True."
        ) from error


def register_case(case: BenchmarkCase, pdf: bytes) -> int:
    definition = case_definition(case)
    input_hash = hashlib.sha256(pdf).digest()
    revision = hashlib.sha256(
        input_hash + json.dumps(definition, ensure_ascii=False, sort_keys=True).encode()
    ).digest()
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO end2end_cases (name, revision, input_sha256, input_pdf, definition)
               VALUES (%s, %s, %s, %s, %s::jsonb)
               ON CONFLICT (revision) DO NOTHING RETURNING id""",
            (
                case.name,
                revision,
                input_hash,
                pdf,
                json.dumps(definition, ensure_ascii=False),
            ),
        )
        row = cursor.fetchone()
        if row is None:
            cursor.execute(
                "SELECT id FROM end2end_cases WHERE revision = %s", (revision,)
            )
            row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Could not register benchmark case")
        return int(row[0])


def create_suite(version: str, dirty: bool, settings: dict[str, object]) -> int:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO end2end_suites (code_version, working_tree_dirty, settings)
               VALUES (%s, %s, %s::jsonb) RETURNING id""",
            (version, dirty, json.dumps(settings)),
        )
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Could not create benchmark suite")
        return int(row[0])


def create_attempt(suite_id: int, case_id: int, iteration: int) -> int:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO end2end_attempts (suite_id, case_id, iteration)
               VALUES (%s, %s, %s) RETURNING id""",
            (suite_id, case_id, iteration),
        )
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Could not create benchmark attempt")
        return int(row[0])


def link_run(attempt_id: int, run_id: int) -> None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            "UPDATE end2end_attempts SET run_id = %s WHERE id = %s",
            (run_id, attempt_id),
        )


def save_pdf(attempt_id: int, content: bytes) -> None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            "UPDATE end2end_attempts SET pdf_content = %s WHERE id = %s",
            (content, attempt_id),
        )


def finish_attempt(result: AttemptResult) -> None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """UPDATE end2end_attempts SET result = %s::jsonb, completed_at = CURRENT_TIMESTAMP
               WHERE id = %s""",
            (json.dumps(asdict(result), ensure_ascii=False), result.attempt_id),
        )


def finish_suite(suite_id: int, status: str, report: dict[str, object]) -> None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """UPDATE end2end_suites SET status = %s, report = %s::jsonb,
               completed_at = CURRENT_TIMESTAMP WHERE id = %s""",
            (status, json.dumps(report, ensure_ascii=False), suite_id),
        )


def load_comparison_entries(suite_id: int) -> Iterator[ComparisonEntry]:
    with (
        open_connection() as connection,
        connection.cursor(name="end2end_comparison") as cursor,
    ):
        cursor.itersize = 1
        cursor.execute(
            """SELECT c.name, a.iteration, c.input_pdf, a.pdf_content, a.result
               FROM end2end_attempts a
               JOIN end2end_cases c ON c.id = a.case_id
               WHERE a.suite_id = %s ORDER BY a.id""",
            (suite_id,),
        )
        for row in cursor:
            result = mapping(row[4]) if row[4] is not None else {}
            seconds = result.get("pipeline_seconds")
            token_count = mapping(result["pipeline_tokens"]).get("totalTokens") if result.get("pipeline_tokens") is not None else None
            yield ComparisonEntry(
                str(row[0]),
                int(row[1]),
                bytes(row[2]),
                bytes(row[3]) if row[3] is not None else None,
                _comparison_score(result.get("quality_score")),
                _comparison_score(result.get("pdf_score")),
                result.get("passed") is True,
                _comparison_score(result.get("ocr_score")),
                _comparison_score(result.get("judge_confidence")),
                float(seconds) if isinstance(seconds, (int, float)) else None,
                token_count if isinstance(token_count, int) else None,
            )


def save_suite_comparison(suite_id: int, rendered: RenderedPdf) -> None:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """UPDATE end2end_suites SET comparison_pdf = %s, comparison_page_count = %s
               WHERE id = %s""",
            (rendered.content, rendered.page_count, suite_id),
        )
        if cursor.rowcount != 1:
            raise ValueError("Comparison suite is not registered")


def _comparison_score(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("Stored comparison score must be numeric")
    if not isfinite(value) or not 0 <= value <= 100:
        raise ValueError("Stored comparison score must be between 0 and 100")
    return float(value)


def load_baseline(suite_id: int, settings: dict[str, object]) -> dict[str, object]:
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT status, settings, report FROM end2end_suites WHERE id = %s",
            (suite_id,),
        )
        row = cursor.fetchone()
        if row is None or row[0] not in {"PASSED", "FAILED"}:
            raise ValueError("Baseline must be a completed benchmark suite")
        baseline_settings = mapping(row[1])
        for key in ("case_ids", "scorer_version", "judge", "judge_prompt_version"):
            if baseline_settings.get(key) != settings.get(key):
                raise ValueError(f"Baseline has incompatible {key}")
        return mapping(row[2])
