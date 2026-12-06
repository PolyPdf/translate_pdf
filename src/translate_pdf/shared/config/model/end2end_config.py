from dataclasses import dataclass
from math import isfinite
from pathlib import Path

from ...litellm.model.llm_config import LlmConfig
from .constant import DEFAULT_END2END_MANIFEST, DEFAULT_END2END_RESULTS_DIRECTORY


@dataclass(frozen=True)
class End2EndConfig:
    manifest: Path = DEFAULT_END2END_MANIFEST
    results_directory: Path = DEFAULT_END2END_RESULTS_DIRECTORY
    final_language: str = "spa"
    file: str | None = None
    cases: tuple[str, ...] | None = None
    repetitions: int = 3
    minimum_score: float = 90
    maximum_drop: float = 2
    baseline_suite_id: int | None = None
    judge: LlmConfig | None = None

    def __post_init__(self) -> None:
        _validate_final_language(self.final_language)
        _validate_repetitions(self.repetitions)
        for name, value in (
            ("minimum_score", self.minimum_score),
            ("maximum_drop", self.maximum_drop),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not isfinite(value)
                or not 0 <= value <= 100
            ):
                raise ValueError(f"end2end.{name} must be between 0 and 100")
        if self.file is not None and self.cases is not None:
            raise ValueError("Choose end2end.file or end2end.cases")
        if self.baseline_suite_id is not None and (
            isinstance(self.baseline_suite_id, bool) or self.baseline_suite_id < 1
        ):
            raise ValueError("end2end.baseline_suite_id must be a positive integer")


def _validate_final_language(value: object) -> None:
    if (
        not isinstance(value, str)
        or not value.strip()
        or value != value.strip()
        or not value.isascii()
    ):
        raise ValueError("end2end.final_language must be a non-empty ASCII tag")


def _validate_repetitions(value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("end2end.repetitions must be a positive integer")
