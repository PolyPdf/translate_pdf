from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ...output.model.constant import DEFAULT_OUTPUT_PATH
from .constant import DEFAULT_INPUT_PATH


@dataclass(frozen=True)
class FileContext:
    name: str
    input_file_path: Path
    output_path: Path

    @classmethod
    def from_name(
        cls,
        name: str,
        input_file_path: Path | None = None,
        output_path: Path | None = None,
    ) -> FileContext:
        resolved_input_path = (
            input_file_path
            if input_file_path is not None
            else Path(DEFAULT_INPUT_PATH) / f"{name}.pdf"
        )
        resolved_output_path = (
            output_path if output_path is not None else Path(DEFAULT_OUTPUT_PATH)
        )
        return cls(name, resolved_input_path, resolved_output_path)
