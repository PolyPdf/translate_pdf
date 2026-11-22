import hashlib
import json
import logging
import os
from dataclasses import fields, is_dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING

import pymupdf

from ...ocr2pdf.model.constant import LLM_OCR_SYSTEM_PROMPT, LLM_OCR_USER_PROMPT
from ...shared.database.utils.document_repository import sha256_file
from ...shared.database.utils.text2pdf_repository import get_cached_pdf, save_cached_pdf
from ...shared.document.model.document_type import DocumentType
from ...shared.image.model.constant import LLM_IMAGE_SETTINGS
from ...shared.litellm.model.llm_config import LlmConfig
from ...shared.output.model.constant import DOCUMENTS_DIRECTORY
from ...shared.pdf.utils.validation import validate_pdf
from ...translate.model.constant import TRANSLATION_PROMPT_VERSION
from ..model.constant import (
    FINAL_PDF_CACHE_DIRECTORY,
    FINAL_PDF_CACHE_VERSION,
    FONT_SELECTION_PROMPT,
    LAYOUT_PROMPT,
)
from ..model.rendered_pdf import RenderedPdf
from .font_assets import load_font_assets

if TYPE_CHECKING:
    from ...shared.config.model.app_config import AppConfig

logger = logging.getLogger(__name__)


def build_final_pdf_cache_key(source_pdf: Path, config: AppConfig) -> str:
    """Fingerprint every output dependency, without credentials or run locations."""
    validate_pdf(source_pdf)
    return hash_final_pdf_cache_settings(
        build_final_pdf_cache_settings(source_pdf, config)
    )


def build_final_pdf_cache_settings(
    source_pdf: Path, config: AppConfig
) -> dict[str, object]:
    font_paths = {
        asset.path.resolve()
        for asset in load_font_assets(config.text2pdf.fonts_directory)
    }
    if config.text2pdf.font_family:
        explicit_font = Path(config.text2pdf.font_family)
        if explicit_font.is_file():
            font_paths.add(explicit_font.resolve())
    settings: dict[str, object] = {
        "version": FINAL_PDF_CACHE_VERSION,
        "renderer": pymupdf.VersionBind,
        "source": sha256_file(source_pdf).hex(),
        "document_type": DocumentType.MANGA,
        "ocr_provider": config.ocr_provider,
        "ocr": public_settings(config.ocr),
        "translation_provider": config.translation_provider,
        "translation": public_settings(config.translation),
        "source_language": config.source_language or config.ocr.ocr_language.value,
        "target_language": config.target_language,
        "text2pdf": public_settings(config.text2pdf),
        "fonts": [
            {"path": path.as_posix(), "sha256": sha256_file(path).hex()}
            for path in sorted(font_paths)
        ],
        "prompts": [
            TRANSLATION_PROMPT_VERSION,
            LLM_OCR_SYSTEM_PROMPT,
            LLM_OCR_USER_PROMPT,
            FONT_SELECTION_PROMPT,
            LAYOUT_PROMPT,
        ],
    }
    settings["image_processing"] = dict(LLM_IMAGE_SETTINGS)
    return settings


def hash_final_pdf_cache_settings(settings: dict[str, object]) -> str:
    identity_settings = dict(settings)
    ocr_settings = identity_settings.get("ocr")
    if isinstance(ocr_settings, dict):
        # Concurrency affects scheduling, while the full settings remain persisted.
        identity_settings["ocr"] = {
            key: value for key, value in ocr_settings.items() if key != "max_workers"
        }
    serialized = json.dumps(
        identity_settings, sort_keys=True, ensure_ascii=True, separators=(",", ":")
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def find_cached_final_pdf(output_directory: Path, cache_key: str) -> Path | None:
    cached = get_cached_pdf(cache_key)
    if cached is None:
        return None
    if (
        cached.sha256 != hashlib.sha256(cached.content).digest()
        or not cached.content.startswith(b"%PDF-")
        or cached.page_count < 1
    ):
        logger.warning("Final PDF database cache ignored: integrity check failed")
        return None
    # Disk exports are write-only, even if they already exist or are corrupted.
    return _write_cached_pdf(output_directory, cache_key, cached.content)


def store_final_pdf(
    output_directory: Path,
    cache_key: str,
    run_id: int,
    rendered: RenderedPdf,
    settings: dict[str, object],
) -> Path:
    """Persist the in-memory PDF before publishing a write-only disk export."""
    if rendered.page_count < 1 or not rendered.content.startswith(b"%PDF-"):
        raise ValueError("Only a completed PDF can be cached")
    save_cached_pdf(cache_key, run_id, settings, rendered.content, rendered.page_count)
    cached_pdf = _write_cached_pdf(output_directory, cache_key, rendered.content)
    logger.info("Final PDF cache stored artifact: %s", cached_pdf.as_posix())
    return cached_pdf


def _write_cached_pdf(output_directory: Path, cache_key: str, content: bytes) -> Path:
    directory = (
        output_directory.parent / DOCUMENTS_DIRECTORY / FINAL_PDF_CACHE_DIRECTORY
    )
    directory.mkdir(parents=True, exist_ok=True)
    cached_pdf = directory / f"{cache_key}.pdf"
    with NamedTemporaryFile(dir=directory, delete=False) as temporary:
        temporary_pdf = Path(temporary.name)
    try:
        temporary_pdf.write_bytes(content)
        os.replace(temporary_pdf, cached_pdf)
    finally:
        temporary_pdf.unlink(missing_ok=True)
    return cached_pdf


def public_settings(value: object) -> object:
    if isinstance(value, tuple):
        return [public_settings(item) for item in value]
    if isinstance(value, LlmConfig):
        return value.public_settings
    if is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: public_settings(getattr(value, field.name))
            for field in fields(value)
            if field.name != "api_key"
        }
    if isinstance(value, Path):
        return value.resolve().as_posix()
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    raise TypeError("Unsupported final PDF cache configuration value")
