import hashlib
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from shutil import copy2

from ..model.constant import (
    ARTIFACTS_DIRECTORY,
    DEFAULT_OUTPUT_PATH,
    DOCUMENTS_DIRECTORY,
    INPUT_DIRECTORY,
)

logger = logging.getLogger(__name__)


def generate_output_path(output_path: Path | None = None) -> Path:
    if output_path is None:
        output_path = Path(DEFAULT_OUTPUT_PATH)
    output_path.mkdir(parents=True, exist_ok=True)
    return output_path


def generate_run_path(output_path: Path | None = None) -> Path:
    current_time = datetime.now().strftime("%Y%m%d%H%M%S")
    run_path = generate_output_path(output_path) / current_time
    run_path.mkdir(parents=True, exist_ok=True)
    return run_path


def copy_input_file(input_file: Path, run_path: Path) -> Path:
    if not input_file.is_file():
        raise FileNotFoundError(f"Input file does not exist: {input_file}")

    stored_input_file = run_path / INPUT_DIRECTORY / input_file.name
    stored_input_file.parent.mkdir(parents=True, exist_ok=True)
    copy2(input_file, stored_input_file)
    logger.info(
        "Input document stored source: %s output: %s",
        input_file.as_posix(),
        stored_input_file.as_posix(),
    )
    return stored_input_file


def store_document_file(input_file: Path, output_path: Path, file_sha256: bytes) -> Path:
    documents_path = generate_output_path(output_path) / DOCUMENTS_DIRECTORY
    documents_path.mkdir(parents=True, exist_ok=True)
    stored_file = documents_path / f"{file_sha256.hex()}{input_file.suffix.lower()}"
    if stored_file.is_file() and _sha256_file(stored_file) == file_sha256:
        return stored_file

    with tempfile.NamedTemporaryFile(dir=documents_path, delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        copy2(input_file, temporary_path)
        os.replace(temporary_path, stored_file)
    finally:
        temporary_path.unlink(missing_ok=True)
    logger.info("Document cache stored path: %s", stored_file.as_posix())
    return stored_file


def _sha256_file(file_path: Path) -> bytes:
    digest = hashlib.sha256()
    with file_path.open("rb") as input_file:
        for chunk in iter(lambda: input_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.digest()


def get_output_file_name(
    run_path: Path,
    feature_name: str,
    file_name: str,
) -> Path:
    artifacts_path = run_path / ARTIFACTS_DIRECTORY / feature_name
    artifacts_path.mkdir(parents=True, exist_ok=True)
    return artifacts_path / f"{file_name}.txt"
