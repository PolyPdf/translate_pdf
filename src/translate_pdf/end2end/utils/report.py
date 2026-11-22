from collections.abc import Sequence
from math import ceil
from statistics import fmean, pstdev

from translate_pdf.shared.litellm.utils.token_usage import (
    empty_token_usage,
    merge_token_usage,
)

from ..model.attempt_result import AttemptResult
from .corpus import mapping


def build_report(
    results: Sequence[AttemptResult],
    baseline: dict[str, object] | None,
    maximum_drop: float,
) -> dict[str, object]:
    cases: dict[str, object] = {}
    baseline_cases = mapping(baseline["cases"]) if baseline is not None else {}
    regressions: list[str] = []
    for name in sorted({result.case_name for result in results}):
        attempts = [result for result in results if result.case_name == name]
        scores = [result.quality_score for result in attempts]
        mean = fmean(scores)
        pdf_mean = fmean(result.pdf_score or 0 for result in attempts)
        previous = mapping(baseline_cases[name]) if baseline is not None else None
        delta = (
            mean - _number(previous["mean_quality"]) if previous is not None else None
        )
        pdf_delta = (
            pdf_mean - _number(previous["mean_pdf_score"])
            if previous is not None
            else None
        )
        ocr_mean = fmean(result.ocr_score for result in attempts)
        ocr_delta = (
            ocr_mean - _number(previous["mean_ocr_score"])
            if previous is not None
            else None
        )
        if any(
            value is not None and value < -maximum_drop
            for value in (delta, pdf_delta, ocr_delta)
        ):
            regressions.append(name)
        cases[name] = {
            "attempts": len(attempts),
            "mean_quality": round(mean, 3),
            "minimum_quality": min(scores),
            "quality_stddev": round(pstdev(scores), 3),
            "mean_ocr_score": round(ocr_mean, 3),
            "mean_pdf_score": round(pdf_mean, 3),
            "baseline_quality_delta": round(delta, 3) if delta is not None else None,
            "baseline_pdf_delta": round(pdf_delta, 3)
            if pdf_delta is not None
            else None,
            "baseline_ocr_delta": round(ocr_delta, 3)
            if ocr_delta is not None
            else None,
            "passed": all(result.passed for result in attempts)
            and name not in regressions,
        }
    pipeline_tokens, judge_tokens = empty_token_usage(), empty_token_usage()
    for result in results:
        pipeline_tokens = merge_token_usage(pipeline_tokens, result.pipeline_tokens)
        judge_tokens = merge_token_usage(judge_tokens, result.judge_tokens)
    durations = sorted(result.pipeline_seconds for result in results)
    return {
        "passed": all(result.passed for result in results) and not regressions,
        "attempts": len(results),
        "pipeline_success_rate": 100
        * sum(result.pipeline_success for result in results)
        / len(results),
        "quality_pass_rate": 100
        * sum(result.passed for result in results)
        / len(results),
        "mean_quality": round(fmean(result.quality_score for result in results), 3),
        "mean_pipeline_seconds": fmean(durations),
        "p95_pipeline_seconds": durations[max(0, ceil(len(durations) * 0.95) - 1)],
        "total_pipeline_seconds": sum(durations),
        "total_evaluation_seconds": sum(
            result.evaluation_seconds for result in results
        ),
        "pipeline_tokens": pipeline_tokens,
        "judge_tokens": judge_tokens,
        "pipeline_token_usage_complete": all(
            result.pipeline_success
            and result.pipeline_tokens["calls"]
            == result.pipeline_tokens["reportedCalls"]
            for result in results
        ),
        "judge_token_usage_complete": all(
            result.judge_tokens["calls"] == result.judge_tokens["reportedCalls"]
            for result in results
        ),
        "regressions": regressions,
        "cases": cases,
    }


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("Baseline score must be numeric")
    return float(value)
