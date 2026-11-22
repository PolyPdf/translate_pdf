import logging
import subprocess
import sys
from dataclasses import asdict, replace
from datetime import UTC, datetime
from importlib.metadata import version as package_version
from math import isfinite
from pathlib import Path
from time import perf_counter

import pymupdf

from translate_pdf.shared.config.model.app_config import AppConfig
from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.shared.logging.utils.logging_config import configure_logging
from translate_pdf.shared.pdf.utils.validation import validate_pdf
from translate_pdf.text2pdf.utils.final_pdf_cache import public_settings

from .model.attempt_result import AttemptResult
from .model.constant import JUDGE_PROMPT_VERSION, PROJECT_ROOT, SCORER_VERSION
from .utils.comparison_pdf import render_comparison_pdf
from .utils.corpus import load_cases, select_cases
from .utils.dev_mode import require_dev_mode
from .utils.evaluation import evaluate
from .utils.exports import export_pdf, export_report, model_directory
from .utils.pipeline import run_pipeline
from .utils.report import build_report
from .utils.repository import (
    create_attempt,
    create_suite,
    finish_attempt,
    finish_suite,
    load_baseline,
    load_comparison_entries,
    register_case,
    save_suite_comparison,
    verify_benchmark_schema,
)

logger = logging.getLogger(__name__)


def run_suite(
    config: AppConfig,
    *,
    manifest: Path | None = None,
    repetitions: int | None = None,
    minimum_score: float | None = None,
    baseline_suite_id: int | None = None,
    maximum_drop: float | None = None,
    judge: LlmConfig | None = None,
    case_names: tuple[str, ...] | None = None,
    sample_filename: str | None = None,
    results_directory: Path | None = None,
) -> dict[str, object]:
    """Run fresh OCR, translation and rendering for every case and repetition."""
    require_dev_mode()
    options = config.end2end
    repetitions = options.repetitions if repetitions is None else repetitions
    minimum_score = options.minimum_score if minimum_score is None else minimum_score
    maximum_drop = options.maximum_drop if maximum_drop is None else maximum_drop
    baseline_suite_id = (
        options.baseline_suite_id if baseline_suite_id is None else baseline_suite_id
    )
    judge = options.judge if judge is None else judge
    if sample_filename is None and case_names is None:
        sample_filename, case_names = options.file, options.cases
    results_directory = results_directory or options.results_directory
    if not results_directory.is_absolute():
        results_directory = PROJECT_ROOT / results_directory
    results_directory = results_directory.resolve()
    manifest = manifest or options.manifest
    if not manifest.is_absolute():
        manifest = PROJECT_ROOT / manifest
    if (
        isinstance(repetitions, bool)
        or not isinstance(repetitions, int)
        or repetitions < 1
    ):
        raise ValueError("repetitions must be a positive integer")
    for name, value in (
        ("minimum_score", minimum_score),
        ("maximum_drop", maximum_drop),
    ):
        if isinstance(value, bool) or not isfinite(value) or not 0 <= value <= 100:
            raise ValueError(f"{name} must be between 0 and 100")
    config = replace(
        config, no_cache=True, write_artifacts=False, output_directory=results_directory
    )
    cases = select_cases(
        load_cases(manifest or options.manifest),
        sample_filename=sample_filename,
        case_names=case_names,
    )
    verify_benchmark_schema()
    case_ids: dict[str, int] = {}
    for case in cases:
        validate_pdf(case.pdf)
        content = case.pdf.read_bytes()  # Original, version-controlled input fixtures.
        with pymupdf.open(stream=content, filetype="pdf") as document:
            if document.page_count != len(case.pages):
                raise ValueError(f"Reference page count differs for case {case.name}")
        case_ids[case.name] = register_case(case, content)
    version = _git("rev-parse", "HEAD")
    dirty = bool(_git("status", "--porcelain"))
    settings: dict[str, object] = {
        "case_ids": case_ids,
        "sample_filename": sample_filename,
        "repetitions": repetitions,
        "minimum_score": minimum_score,
        "maximum_drop": maximum_drop,
        "baseline_suite_id": baseline_suite_id,
        "scorer_version": SCORER_VERSION,
        "judge_prompt_version": JUDGE_PROMPT_VERSION,
        "judge": judge.public_settings if judge else None,
        "final_language": options.final_language,
        "app_config": public_settings(config),
        "python_version": sys.version,
        "packages": {name: package_version(name) for name in ("litellm", "pymupdf")},
        "cache_disabled": True,
        "case_overrides": {
            case.name: {
                "input_pdf": str(case.pdf),
                "source_language": case.source_language.value,
                "final_language": options.final_language,
            }
            for case in cases
        },
    }
    baseline = (
        load_baseline(baseline_suite_id, settings)
        if baseline_suite_id is not None
        else None
    )
    suite_id = create_suite(version, dirty, settings)
    results: list[AttemptResult] = []
    exports = model_directory(results_directory, config.translation.model)
    selection = cases[0].name if len(cases) == 1 else f"batch-{len(cases)}-samples"
    timestamp = datetime.now(UTC).strftime("%Y-%m-%d_%H-%M-%SZ")
    run_directory = (
        exports / f"{timestamp}_{selection}_{repetitions}-repeats_suite-{suite_id}"
    )
    run_directory.mkdir(parents=True, exist_ok=False)
    log_file = run_directory / "end2end.log"
    configure_logging(log_file)
    output = run_directory / "steps"
    logger.info(
        "End-to-end suite started suite: %s model: %s samples: %s repetitions: %s results: %s",
        suite_id,
        config.translation.model,
        len(cases),
        repetitions,
        run_directory,
    )
    logger.info(
        "Using application OCR provider: %s model: %s; OCR language follows each sample; final language: %s; lettering model: %s; judge: %s",
        config.ocr_provider.value,
        config.ocr.llm_ocr.model,
        options.final_language,
        (config.text2pdf.llm or config.translation).model,
        judge.model if judge else "disabled",
    )
    export_config: dict[str, object] = {
        "suite_id": suite_id,
        "code_version": version,
        "working_tree_dirty": dirty,
        **settings,
        "results_directory": run_directory.resolve().as_posix(),
    }
    started = perf_counter()
    started_at = datetime.now(UTC).isoformat()
    try:
        for case in cases:
            for iteration in range(1, repetitions + 1):
                attempt_id = create_attempt(suite_id, case_ids[case.name], iteration)
                logger.info(
                    "End-to-end attempt suite: %s case: %s source_language: %s final_language: %s iteration: %s/%s",
                    suite_id,
                    case.name,
                    case.source_language.value,
                    options.final_language,
                    iteration,
                    repetitions,
                )
                run_pdf = (
                    run_directory
                    / "output"
                    / case.name
                    / f"repetition-{iteration:02d}.pdf"
                )
                pipeline = run_pipeline(
                    case,
                    config,
                    output / case.name / str(iteration),
                    attempt_id,
                    run_pdf,
                    log_file=log_file,
                )
                result = evaluate(
                    case, pipeline, attempt_id, iteration, minimum_score, judge
                )
                result = replace(
                    result,
                    output_pdf=run_pdf.resolve().as_posix()
                    if pipeline.pdf is not None
                    else None,
                )
                finish_attempt(result)
                results.append(result)
                logger.info(
                    "End-to-end result case: %s passed: %s quality: %.3f pdf: %s seconds: %.3f tokens: %s",
                    case.name,
                    result.passed,
                    result.quality_score,
                    result.pdf_score,
                    result.pipeline_seconds,
                    result.pipeline_tokens["totalTokens"],
                )
        comparison_started = perf_counter()
        aggregate = build_report(results, baseline, maximum_drop)
        logger.info(
            "Building comparison and run summary suite: %s attempts: %s",
            suite_id,
            len(results),
        )
        comparison = render_comparison_pdf(
            load_comparison_entries(suite_id),
            suite_id=suite_id,
            model=config.translation.model,
            summary=aggregate,
        )
        save_suite_comparison(suite_id, comparison)
        comparison_path = run_directory / "comparison.pdf"
        export_pdf(
            (comparison_path,),
            comparison.content,
        )
        report = {
            "suite_id": suite_id,
            "code_version": version,
            "working_tree_dirty": dirty,
            "settings": settings,
            **aggregate,
            "results": [asdict(result) for result in results],
            "comparison_pdf": comparison_path.resolve().as_posix(),
            "comparison_pages": comparison.page_count,
            "comparison_duration_seconds": perf_counter() - comparison_started,
            "duration_seconds": perf_counter() - started,
            "started_at": started_at,
            "completed_at": datetime.now(UTC).isoformat(),
            "results_directory": run_directory.resolve().as_posix(),
            "log_file": log_file.resolve().as_posix(),
        }
        finish_suite(suite_id, "PASSED" if report["passed"] else "FAILED", report)
    except Exception as error:
        failure: dict[str, object] = {
            "error_type": type(error).__name__,
            "completed_attempts": len(results),
            "results_directory": run_directory.resolve().as_posix(),
            "log_file": log_file.resolve().as_posix(),
        }
        logger.error(
            "End-to-end suite failed suite: %s completed_attempts: %s error_type: %s",
            suite_id,
            len(results),
            type(error).__name__,
        )
        finish_suite(suite_id, "ERROR", failure)
        export_report(
            exports, suite_id, failure, export_config, run_directory=run_directory
        )
        raise
    export_report(exports, suite_id, report, export_config, run_directory=run_directory)
    logger.info(
        "End-to-end suite completed suite: %s passed: %s report: %s",
        suite_id,
        report["passed"],
        run_directory / "report.json",
    )
    return report


def _git(*arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments],
        cwd=Path(__file__).parent,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
