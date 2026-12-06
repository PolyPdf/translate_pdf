from collections.abc import Sequence
from math import ceil
from statistics import fmean, pstdev

from translate_pdf.shared.litellm.model.token_usage import TokenUsage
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
    cases, regressions = _summarize_cases(results, baseline, maximum_drop)
    pipeline_tokens, judge_tokens = _combined_token_usage(results)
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


def _summarize_cases(
    results: Sequence[AttemptResult],
    baseline: dict[str, object] | None,
    maximum_drop: float,
) -> tuple[dict[str, object], list[str]]:
    baseline_cases = mapping(baseline["cases"]) if baseline is not None else {}
    cases: dict[str, object] = {}
    regressions: list[str] = []
    for name in sorted({result.case_name for result in results}):
        attempts = [result for result in results if result.case_name == name]
        previous = mapping(baseline_cases[name]) if baseline is not None else None
        case_summary, regressed = _build_case_summary(
            attempts, previous, maximum_drop
        )
        cases[name] = case_summary
        if regressed:
            regressions.append(name)
    return cases, regressions


def _build_case_summary(
    attempts: Sequence[AttemptResult],
    previous: dict[str, object] | None,
    maximum_drop: float,
) -> tuple[dict[str, object], bool]:
    scores = [result.quality_score for result in attempts]
    mean_quality = fmean(scores)
    mean_pdf = fmean(result.pdf_score or 0 for result in attempts)
    mean_ocr = fmean(result.ocr_score for result in attempts)
    quality_delta = _baseline_delta(mean_quality, previous, "mean_quality")
    pdf_delta = _baseline_delta(mean_pdf, previous, "mean_pdf_score")
    ocr_delta = _baseline_delta(mean_ocr, previous, "mean_ocr_score")
    regressed = _exceeds_maximum_drop(
        (quality_delta, pdf_delta, ocr_delta), maximum_drop
    )
    return (
        {
            "attempts": len(attempts),
            "mean_quality": round(mean_quality, 3),
            "minimum_quality": min(scores),
            "quality_stddev": round(pstdev(scores), 3),
            "mean_ocr_score": round(mean_ocr, 3),
            "mean_pdf_score": round(mean_pdf, 3),
            "baseline_quality_delta": _rounded_delta(quality_delta),
            "baseline_pdf_delta": _rounded_delta(pdf_delta),
            "baseline_ocr_delta": _rounded_delta(ocr_delta),
            "passed": all(result.passed for result in attempts) and not regressed,
        },
        regressed,
    )


def _baseline_delta(
    score: float,
    previous: dict[str, object] | None,
    setting_name: str,
) -> float | None:
    if previous is None:
        return None
    return score - _number(previous[setting_name])


def _exceeds_maximum_drop(
    deltas: tuple[float | None, ...], maximum_drop: float
) -> bool:
    return any(delta is not None and delta < -maximum_drop for delta in deltas)


def _rounded_delta(value: float | None) -> float | None:
    return round(value, 3) if value is not None else None


def _combined_token_usage(
    results: Sequence[AttemptResult],
) -> tuple[TokenUsage, TokenUsage]:
    pipeline_tokens, judge_tokens = empty_token_usage(), empty_token_usage()
    for result in results:
        pipeline_tokens = merge_token_usage(pipeline_tokens, result.pipeline_tokens)
        judge_tokens = merge_token_usage(judge_tokens, result.judge_tokens)
    return pipeline_tokens, judge_tokens


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("Baseline score must be numeric")
    return float(value)
