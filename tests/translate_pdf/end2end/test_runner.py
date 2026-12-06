from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from translate_pdf.end2end import runner
from translate_pdf.end2end.model.attempt_result import AttemptResult
from translate_pdf.end2end.model.benchmark_case import BenchmarkCase
from translate_pdf.end2end.model.end2end_config import End2EndConfig
from translate_pdf.end2end.model.pipeline_result import PipelineResult
from translate_pdf.end2end.model.reference_page import ReferencePage
from translate_pdf.end2end.model.setup_error import End2EndSetupError
from translate_pdf.end2end.runner import run_suite
from translate_pdf.end2end.utils.exports import export_report as write_report
from translate_pdf.ocr2pdf.model.ocr_language import OCRLanguage
from translate_pdf.shared.config.model.app_config import AppConfig
from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf

from .helpers import make_attempt, make_case, make_pdf


@dataclass
class RunnerObservations:
    attempts: list[int]
    finished_attempts: list[AttemptResult]
    suites: list[tuple[int, str, dict[str, object]]]
    pipelines: list[tuple[str, int, Path, Path, Path | None]]
    configs: list[tuple[Path, int, dict[str, object]]]
    baseline_ids: list[int]
    comparisons: list[tuple[int, RenderedPdf]]


def _install_runner_mocks(
    monkeypatch: pytest.MonkeyPatch,
    cases: list[BenchmarkCase],
    *,
    dirty: bool = False,
    pipeline_pdf: bytes | None = None,
    evaluate_error: Exception | None = None,
    comparison_error: Exception | None = None,
) -> RunnerObservations:
    observations = RunnerObservations([], [], [], [], [], [], [])
    monkeypatch.setattr(runner, "require_dev_mode", lambda: None)
    monkeypatch.setattr(runner, "load_cases", lambda manifest: cases)
    monkeypatch.setattr(runner, "verify_benchmark_schema", lambda: None)
    monkeypatch.setattr(runner, "register_case", lambda case, content: len(observations.configs) + len(cases))
    monkeypatch.setattr(runner, "_git", lambda *args: "revision" if args[0] == "rev-parse" else "modified" if dirty else "")
    monkeypatch.setattr(runner, "package_version", lambda name: "0.test")
    monkeypatch.setattr(runner, "create_suite", lambda version, tree_dirty, settings: 20)

    def create_attempt(suite_id: int, case_id: int, iteration: int) -> int:
        attempt_id = len(observations.attempts) + 1
        observations.attempts.append(attempt_id)
        return attempt_id

    def run_pipeline(
        case: BenchmarkCase,
        config: AppConfig,
        output: Path,
        attempt_id: int,
        exported_pdf: Path,
        run_pdf: Path | None = None,
        log_file: Path | None = None,
    ) -> PipelineResult:
        observations.pipelines.append((case.name, attempt_id, output, exported_pdf, run_pdf))
        if pipeline_pdf is not None:
            for destination in (exported_pdf, run_pdf):
                if destination is not None:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(pipeline_pdf)
        return PipelineResult(30 + attempt_id, pipeline_pdf is not None, 1.0, None, None, pipeline_pdf, [], [])

    def evaluate(
        case: BenchmarkCase,
        pipeline_result: PipelineResult,
        attempt_id: int,
        iteration: int,
        minimum_score: float,
        judge: LlmConfig | None,
    ) -> AttemptResult:
        if evaluate_error is not None:
            raise evaluate_error
        return make_attempt(
            attempt_id=attempt_id,
            case_name=case.name,
            iteration=iteration,
            passed=pipeline_result.success,
            pipeline_success=pipeline_result.success,
            pdf=98 if pipeline_result.success else None,
        )

    monkeypatch.setattr(runner, "create_attempt", create_attempt)
    monkeypatch.setattr(runner, "run_pipeline", run_pipeline)
    monkeypatch.setattr(runner, "evaluate", evaluate)
    monkeypatch.setattr(runner, "finish_attempt", observations.finished_attempts.append)
    monkeypatch.setattr(
        runner,
        "finish_suite",
        lambda suite_id, status, report: observations.suites.append((suite_id, status, report)),
    )
    monkeypatch.setattr(runner, "configure_logging", lambda path: None)
    monkeypatch.setattr(runner, "load_comparison_entries", lambda suite_id: iter([]))

    def render_comparison(*args: object, **kwargs: object) -> RenderedPdf:
        if comparison_error is not None:
            raise comparison_error
        return RenderedPdf(make_pdf(("comparison",)), 1)

    monkeypatch.setattr(runner, "render_comparison_pdf", render_comparison)
    monkeypatch.setattr(
        runner,
        "save_suite_comparison",
        lambda suite_id, rendered: observations.comparisons.append((suite_id, rendered)),
    )
    monkeypatch.setattr(runner, "export_pdf", lambda paths, content: [path.parent.mkdir(parents=True, exist_ok=True) or path.write_bytes(content) for path in paths])
    def export_report(
        directory: Path,
        suite_id: int,
        report: dict[str, object],
        config: dict[str, object],
        *,
        run_directory: Path | None = None,
    ) -> None:
        observations.configs.append((directory, suite_id, report))
        write_report(directory, suite_id, report, config, run_directory=run_directory)

    monkeypatch.setattr(runner, "export_report", export_report)
    monkeypatch.setattr(
        runner,
        "load_baseline",
        lambda suite_id, settings: (observations.baseline_ids.append(suite_id), {"cases": {case.name: {"mean_quality": 99, "mean_pdf_score": 99, "mean_ocr_score": 99} for case in cases}})[1],
    )
    return observations


def _config(
    results: Path,
    *,
    cases: tuple[str, ...] | None = None,
    file: str | None = None,
    repetitions: int = 1,
    baseline: int | None = None,
    judge: LlmConfig | None = None,
) -> AppConfig:
    return AppConfig(
        end2end=End2EndConfig(
            results_directory=results,
            cases=cases,
            file=file,
            repetitions=repetitions,
            baseline_suite_id=baseline,
            judge=judge,
        )
    )


def test_run_suite_runs_a_configured_batch_and_exports_all_outputs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cases = [make_case(tmp_path / "inputs", name="alpha"), make_case(tmp_path / "inputs", name="beta")]
    observations = _install_runner_mocks(monkeypatch, cases, dirty=True, pipeline_pdf=make_pdf(("translated",)))
    config = _config(tmp_path / "results", cases=("alpha", "beta"), repetitions=2, judge=LlmConfig("judge"))
    report = run_suite(config)
    assert report["passed"] is True
    assert report["attempts"] == 4
    assert report["settings"]["final_language"] == "spa"
    assert report["settings"]["case_overrides"]["alpha"]["source_language"] == OCRLanguage.ENGLISH.value
    assert len(observations.finished_attempts) == 4
    assert observations.suites[0][1] == "PASSED"
    assert observations.comparisons[0][0] == 20
    assert observations.configs[0][0] == runner.model_directory(
        tmp_path / "results", config.translation.model
    )
    run_directory = Path(report["results_directory"])
    assert (run_directory / "comparison.pdf").exists()
    assert (run_directory / "output" / "alpha" / "repetition-01.pdf").exists()
    assert (run_directory / "report.json").exists()
    assert observations.pipelines[0][3].name == "repetition-01.pdf"


def test_run_suite_uses_explicit_overrides_absolute_paths_and_baseline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    case = make_case(tmp_path / "input", source_language=OCRLanguage.JAPANESE)
    observations = _install_runner_mocks(monkeypatch, [case], pipeline_pdf=make_pdf(("translated",)))
    config = _config(tmp_path / "configured-results", repetitions=2, baseline=5)
    baseline = {
        "cases": {
            case.name: {
                "mean_quality": 100,
                "mean_pdf_score": 100,
                "mean_ocr_score": 100,
            }
        }
    }
    monkeypatch.setattr(
        runner,
        "load_baseline",
        lambda suite, settings: (observations.baseline_ids.append(suite), baseline)[1],
    )
    report = run_suite(
        config,
        manifest=case.pdf.parent / "suite.json",
        repetitions=1,
        minimum_score=80,
        maximum_drop=0,
        baseline_suite_id=5,
        judge=LlmConfig("other-judge"),
        sample_filename=case.pdf.name,
        results_directory=tmp_path / "explicit-results",
    )
    assert report["passed"] is False
    assert report["regressions"] == [case.name]
    assert observations.baseline_ids == [5]
    assert observations.suites[0][1] == "FAILED"
    assert observations.pipelines[0][3].parts[-1] == "repetition-01.pdf"


def test_run_suite_resolves_relative_manifest_and_results_from_project_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    case = make_case(tmp_path / "input")
    observations = _install_runner_mocks(monkeypatch, [case], pipeline_pdf=make_pdf())
    monkeypatch.setattr(runner, "PROJECT_ROOT", tmp_path)
    config = AppConfig(
        end2end=End2EndConfig(
            manifest=Path("fixtures/suite.json"),
            results_directory=Path("data/end2end"),
        )
    )
    report = run_suite(config)
    expected_root = tmp_path / "data" / "end2end"
    assert Path(report["results_directory"]).is_relative_to(expected_root)
    assert observations.configs[0][0] == runner.model_directory(
        expected_root, config.translation.model
    )


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"repetitions": True}, "positive integer"),
        ({"repetitions": 0}, "positive integer"),
        ({"repetitions": 1.2}, "positive integer"),
        ({"minimum_score": True}, "between 0 and 100"),
        ({"minimum_score": float("inf")}, "between 0 and 100"),
        ({"minimum_score": 101}, "between 0 and 100"),
        ({"maximum_drop": -1}, "between 0 and 100"),
    ],
)
def test_run_suite_rejects_invalid_options_before_database_work(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    kwargs: dict[str, object],
    message: str,
) -> None:
    monkeypatch.setattr(runner, "require_dev_mode", lambda: None)
    monkeypatch.setattr(runner, "verify_benchmark_schema", lambda: pytest.fail("schema check must not run"))
    config = _config(tmp_path)
    with pytest.raises(ValueError, match=message):
        run_suite(config, **kwargs)


def test_run_suite_requires_dev_mode_and_valid_pdf_page_count(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(runner, "require_dev_mode", lambda: (_ for _ in ()).throw(End2EndSetupError("disabled")))
    config = _config(tmp_path)
    with pytest.raises(End2EndSetupError):
        run_suite(config)
    monkeypatch.setattr(runner, "require_dev_mode", lambda: None)
    monkeypatch.setattr(runner, "verify_benchmark_schema", lambda: None)
    case = make_case(
        tmp_path / "input",
        pages=(
            ReferencePage("first", ("uno",)),
            ReferencePage("second", ("dos",)),
        ),
    )
    case.pdf.write_bytes(make_pdf(("one page",)))
    monkeypatch.setattr(runner, "load_cases", lambda manifest: [case])
    config = _config(tmp_path)
    with pytest.raises(ValueError, match="page count differs"):
        run_suite(config)


def test_run_suite_handles_pipeline_failure_and_comparison_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    case = make_case(tmp_path / "one")
    observations = _install_runner_mocks(monkeypatch, [case], evaluate_error=RuntimeError("failure"))
    first_config = _config(tmp_path / "first")
    with pytest.raises(RuntimeError):
        run_suite(first_config)
    assert observations.suites[-1][1] == "ERROR"
    assert observations.suites[-1][2]["completed_attempts"] == 0
    assert observations.configs

    _install_runner_mocks(monkeypatch, [case], pipeline_pdf=make_pdf(), comparison_error=OSError("compare"))
    second_config = _config(tmp_path / "second")
    with pytest.raises(OSError):
        run_suite(second_config)


def test_git_version_helper_returns_trimmed_output(monkeypatch: pytest.MonkeyPatch) -> None:
    observed: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        runner.subprocess,
        "run",
        lambda *args, **kwargs: (observed.append((args, kwargs)), SimpleNamespace(stdout=" revision\n"))[1],
    )
    assert runner._git("rev-parse", "HEAD") == "revision"
    assert observed[0][0][0] == ["git", "rev-parse", "HEAD"]
    assert observed[0][1]["check"] is True
