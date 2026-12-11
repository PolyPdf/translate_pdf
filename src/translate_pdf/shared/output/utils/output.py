import hashlib
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from shutil import copy2
from uuid import uuid4

from ..model.constant import (
    ARTIFACTS_DIRECTORY,
    DEFAULT_OUTPUT_PATH,
    DOCUMENTS_DIRECTORY,
)

logger = logging.getLogger(__name__)


def generate_output_path(output_path: Path | None = None) -> Path:
    if output_path is None:
        output_path = Path(DEFAULT_OUTPUT_PATH)
    output_path.mkdir(parents=True, exist_ok=True)
    return output_path


def generate_run_path(output_path: Path | None = None) -> Path:
    current_time = datetime.now().strftime("%Y%m%d%H%M%S%f")
    run_path = generate_output_path(output_path) / f"{current_time}-{uuid4().hex}"
    run_path.mkdir(parents=True, exist_ok=False)
    return run_path


def get_document_file_path(
    input_file: Path,
    output_path: Path,
    file_sha256: bytes,
) -> Path:
    documents_path = generate_output_path(output_path).parent / DOCUMENTS_DIRECTORY
    return documents_path / f"{file_sha256.hex()}{input_file.suffix.lower()}"


def store_document_file(input_file: Path, output_path: Path, file_sha256: bytes) -> Path:
    stored_file = get_document_file_path(input_file, output_path, file_sha256)
    documents_path = stored_file.parent
    documents_path.mkdir(parents=True, exist_ok=True)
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
    *,
    create_parent: bool = True,
) -> Path:
    artifacts_path = run_path / ARTIFACTS_DIRECTORY / feature_name
    if create_parent:
        artifacts_path.mkdir(parents=True, exist_ok=True)
    return artifacts_path / f"{file_name}.txt"
