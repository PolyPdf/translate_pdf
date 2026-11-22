import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from translate_pdf.end2end.model.reference_page import ReferencePage
from translate_pdf.end2end.utils import judge as judge_module
from translate_pdf.end2end.utils.exports import (
    export_json,
    export_pdf,
    export_report,
    model_directory,
)
from translate_pdf.end2end.utils.judge import judge_translation, parse_judgment
from translate_pdf.end2end.utils.report import _number, build_report
from translate_pdf.shared.litellm.model.llm_config import LlmConfig

from .helpers import make_attempt


def test_parse_judgment_accepts_valid_structured_response() -> None:
    judgment = parse_judgment('{"score":98,"confidence":92,"reason":"Meaning retained"}')
    assert judgment.score == 98
    assert judgment.confidence == 92


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        '{"score": 1, "confidence": 1, "reason": "ok", "other": 2}',
        '{"score": true, "confidence": 1, "reason": "ok"}',
        '{"score": "1", "confidence": 1, "reason": "ok"}',
        '{"score": 101, "confidence": 1, "reason": "ok"}',
        '{"score": 1, "confidence": -1, "reason": "ok"}',
        '{"score": 1, "confidence": 1, "reason": " "}',
        '{"score":1,"confidence":1,"reason":"' + "x" * 2001 + '"}',
    ],
)
def test_parse_judgment_rejects_invalid_content(content: str) -> None:
    with pytest.raises((ValueError, TypeError)):
        parse_judgment(content)


def test_judge_translation_calls_structured_completion(monkeypatch: pytest.MonkeyPatch) -> None:
    response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="stop",
                message=SimpleNamespace(
                    content='{"score":99,"confidence":90,"reason":"accurate"}'
                ),
            )
        ]
    )
    observed: list[object] = []
    monkeypatch.setattr(judge_module, "complete", lambda *args, **kwargs: (observed.append((args, kwargs)), response)[1])
    judgment = judge_translation(
        LlmConfig("ollama_chat/gemma3:4b"), ReferencePage("hello", ("hola",)), "hola"
    )
    assert judgment.score == 99
    args, kwargs = observed[0]
    assert args[1][1]["role"] == "user"
    assert kwargs["disable_thinking"] is True


@pytest.mark.parametrize(
    "response",
    [
        SimpleNamespace(choices=[]),
        SimpleNamespace(choices=[SimpleNamespace(finish_reason="length", message=None)]),
        SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=None))]),
    ],
)
def test_judge_translation_rejects_incomplete_provider_response(
    monkeypatch: pytest.MonkeyPatch, response: object
) -> None:
    monkeypatch.setattr(judge_module, "complete", lambda *args, **kwargs: response)
    with pytest.raises((ValueError, TypeError), match="Judge"):
        judge_translation(LlmConfig("judge"), ReferencePage("x", ("y",)), "y")


def test_build_report_without_baseline_and_with_complete_usage() -> None:
    usage = {"promptTokens": 2, "completionTokens": 3, "totalTokens": 5, "calls": 1, "reportedCalls": 1}
    report = build_report(
        [make_attempt(pipeline_tokens=usage, judge_tokens=usage)], None, 2
    )
    assert report["passed"] is True
    assert report["pipeline_success_rate"] == 100
    assert report["pipeline_token_usage_complete"] is True
    assert report["judge_token_usage_complete"] is True
    assert report["pipeline_tokens"]["totalTokens"] == 5
    assert report["cases"]["sample"]["baseline_quality_delta"] is None


def test_build_report_detects_baseline_regression_and_missing_usage() -> None:
    baseline = {
        "cases": {
            "sample": {
                "mean_quality": 100,
                "mean_pdf_score": 100,
                "mean_ocr_score": 100,
            }
        }
    }
    result = make_attempt(passed=False, pipeline_success=False)
    report = build_report([result], baseline, 2)
    assert report["passed"] is False
    assert report["regressions"] == ["sample"]
    assert report["pipeline_success_rate"] == 0
    assert report["pipeline_token_usage_complete"] is False
    assert report["judge_token_usage_complete"] is True
    assert report["cases"]["sample"]["passed"] is False


@pytest.mark.parametrize("value", [True, "1", None])
def test_baseline_numbers_must_be_numeric(value: object) -> None:
    with pytest.raises(TypeError, match="numeric"):
        _number(value)


def test_exports_cover_sanitizing_paths_and_multiple_outputs(tmp_path: Path) -> None:
    assert model_directory(tmp_path, "***").name == "model"
    long_name = model_directory(tmp_path, "x" * 90).name
    assert len(long_name) == 64
    export_json(tmp_path / "nested" / "data.json", {"hello": "mundo"})
    assert json.loads((tmp_path / "nested" / "data.json").read_text(encoding="utf-8")) == {"hello": "mundo"}
    paths = (tmp_path / "one.pdf", tmp_path / "sub" / "two.pdf")
    export_pdf(paths, b"pdf bytes")
    assert all(path.read_bytes() == b"pdf bytes" for path in paths)


def test_export_report_writes_latest_and_run_scoped_views(tmp_path: Path) -> None:
    config = {"setting": "public"}
    report = {"passed": True}
    export_report(tmp_path, 12, report, config)
    assert json.loads((tmp_path / "app-config.json").read_text()) == config
    assert json.loads((tmp_path / "runs" / "12" / "report.json").read_text()) == report
    run_directory = tmp_path / "model" / "run"
    export_report(tmp_path, 13, report, config, run_directory=run_directory)
    assert json.loads((run_directory / "app-config.json").read_text()) == config
    assert json.loads((run_directory / "report.json").read_text()) == report
