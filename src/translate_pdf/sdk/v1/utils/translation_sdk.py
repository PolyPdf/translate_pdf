"""Synchronous translation entry point for SDK consumers."""

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from translate_pdf.ocr2pdf.model.metadata import Ocr2PdfMetadata
from translate_pdf.ocr2pdf.ocr2pdf import run_ocr2pdf_step
from translate_pdf.ocr2pdf.providers.ocr_provider_factory import OcrProviderFactory
from translate_pdf.shared.config.database import DatabaseConfig
from translate_pdf.shared.database.model.connection_provider import (
    ConnectionProvider,
    Psycopg2ConnectionPool,
)
from translate_pdf.shared.database.utils.connection_provider import (
    as_connection_provider,
)
from translate_pdf.shared.database.utils.connection_scope import use_connection_provider
from translate_pdf.shared.database.utils.text2pdf_repository import save_cached_pdf
from translate_pdf.shared.file_context.model.file_context import FileContext
from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.shared.pdf.model.constant import (
    MAX_PDF_SIZE_BYTES,
    MAX_PDF_SIZE_MIB,
)
from translate_pdf.shared.pdf.model.pdf_validation_error import PdfValidationError
from translate_pdf.shared.pdf.utils.validation import validate_pdf
from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf
from translate_pdf.text2pdf.text2pdf import run_text2pdf_step
from translate_pdf.text2pdf.utils.final_pdf_cache import (
    build_final_pdf_cache_settings,
    hash_final_pdf_cache_settings,
    load_cached_final_pdf,
)
from translate_pdf.translate.model.metadata import TranslationMetadata
from translate_pdf.translate.providers.translation_provider_factory import (
    TranslationProviderFactory,
)
from translate_pdf.translate.translate import run_translate_step

from ..model.sdk_config import SdkConfig
from ..model.translation_result import TranslationResult


class TranslationSDK:
    """Run one PDF translation synchronously with a host-owned database.

    The host owns request isolation, scheduling, original document retention,
    schema deployment, and any retry policy.
    """

    def __init__(
        self,
        database: DatabaseConfig | ConnectionProvider | Psycopg2ConnectionPool,
        config: SdkConfig | None = None,
    ) -> None:
        """Create an SDK client from direct settings or a caller-owned provider.

        Args:
            database: Direct PostgreSQL settings, a connection provider, or a
                psycopg2 pool owned by the consuming application.
            config: OCR, translation, language, and rendering settings. Defaults
                to ``SdkConfig()`` when omitted.
        """
        self._connection_provider = as_connection_provider(database)
        self._config = config or SdkConfig()

    def translate(
        self,
        source_pdf: bytes | Path,
        *,
        file_name: str | None = None,
        artifact_directory: Path | None = None,
        write_artifacts: bool = False,
    ) -> TranslationResult:
        """Translate one PDF and return its bytes; no job is scheduled.

        When ``artifact_directory`` is supplied, the run report and rendered
        output are retained there. ``write_artifacts`` also retains the OCR and
        translation step artifacts in that directory.

        Args:
            source_pdf: PDF bytes or a path to a PDF readable by this process.
            file_name: Optional PDF filename when ``source_pdf`` is bytes.
            artifact_directory: Optional directory for exported run artifacts.
            write_artifacts: Whether to retain intermediate OCR and translation
                artifacts; requires ``artifact_directory``.

        Returns:
            The rendered PDF bytes, page count, cache status, and database IDs.

        Raises:
            ValueError: If arguments conflict or the filename is invalid.
            TypeError: If the input is not bytes or a ``pathlib.Path``.
        """
        if write_artifacts and artifact_directory is None:
            raise ValueError("artifact_directory is required when writing artifacts")
        with TemporaryDirectory(prefix="translate-pdf-sdk-") as temporary_directory:
            workspace = Path(temporary_directory)
            input_path = self._prepare_input(source_pdf, workspace, file_name)
            validate_pdf(input_path)
            run_path = artifact_directory or workspace / "run"
            run_path.mkdir(parents=True, exist_ok=True)
            output_directory = workspace / "output"
            output_directory.mkdir()
            file_context = FileContext(
                name=input_path.stem,
                input_file_path=input_path,
                output_path=output_directory,
            )
            config_summary = _sdk_config_summary(
                self._config,
                file_context.name,
                write_artifacts,
            )
            cache_settings = build_final_pdf_cache_settings(
                input_path,
                self._config,
            )
            cache_key = hash_final_pdf_cache_settings(cache_settings)

            with use_connection_provider(self._connection_provider):
                if not self._config.no_cache:
                    cached = load_cached_final_pdf(cache_key)
                    if cached is not None:
                        return TranslationResult(
                            content=cached.content,
                            page_count=cached.page_count,
                            document_id=None,
                            run_id=None,
                            cache_hit=True,
                        )

                ocr_result = self._run_ocr(
                    file_context,
                    run_path,
                    config_summary,
                    write_artifacts,
                )
                self._run_translation(ocr_result, run_path, write_artifacts)
                rendered_pdf: RenderedPdf | None = None

                def persist_pdf(rendered: RenderedPdf) -> None:
                    """Store generated PDF bytes and capture the call result."""
                    nonlocal rendered_pdf
                    save_cached_pdf(
                        cache_key,
                        ocr_result.run_id,
                        cache_settings,
                        rendered.content,
                        rendered.page_count,
                    )
                    rendered_pdf = rendered

                run_text2pdf_step(
                    ocr_result.run_id,
                    self._config.text2pdf,
                    self._config.translation,
                    layout_config=self._config.ocr.llm_ocr,
                    on_rendered_pdf=persist_pdf,
                    write_artifacts=write_artifacts,
                    run_path=run_path,
                    source_pdf_path=input_path,
                )
                completed_pdf = cast(RenderedPdf, rendered_pdf)
                return TranslationResult(
                    content=completed_pdf.content,
                    page_count=completed_pdf.page_count,
                    document_id=ocr_result.document_id,
                    run_id=ocr_result.run_id,
                    cache_hit=False,
                )

    def _prepare_input(
        self,
        source_pdf: bytes | Path,
        workspace: Path,
        file_name: str | None,
    ) -> Path:
        """Return a validated source path, staging byte input in the workspace."""
        if isinstance(source_pdf, Path):
            if file_name is not None:
                raise ValueError("file_name is only used when source_pdf is bytes")
            return source_pdf.resolve()
        if len(source_pdf) > MAX_PDF_SIZE_BYTES:
            raise PdfValidationError(
                f"Input PDF exceeds the {MAX_PDF_SIZE_MIB} MiB size limit"
            )
        input_name = Path(file_name or "document.pdf").name
        if not input_name or not input_name.casefold().endswith(".pdf"):
            raise ValueError("file_name must end with .pdf")
        input_path = workspace / input_name
        input_path.write_bytes(source_pdf)
        return input_path

    def _run_ocr(
        self,
        file_context: FileContext,
        run_path: Path,
        config_summary: dict[str, object],
        write_artifacts: bool,
    ) -> Ocr2PdfMetadata:
        """Run OCR and persist its result under the active connection provider."""
        provider = OcrProviderFactory.create(
            self._config.ocr_provider,
            self._config.ocr.llm_ocr,
        )
        result = run_ocr2pdf_step(
            file_context,
            self._config.ocr,
            provider,
            no_cache=self._config.no_cache,
            write_artifacts=write_artifacts,
            run_path=run_path,
            app_config_summary=config_summary,
            persist_source_path=False,
            persist_run_path=False,
        )
        if not result.success:
            raise RuntimeError("OCR step failed")
        return result

    def _run_translation(
        self,
        ocr_result: Ocr2PdfMetadata,
        run_path: Path,
        write_artifacts: bool,
    ) -> TranslationMetadata:
        """Run translation for the OCR output and return its persisted metadata."""
        provider = TranslationProviderFactory.create(
            self._config.translation_provider,
            self._config.translation,
        )
        return run_translate_step(
            ocr_result.run_id,
            self._config.source_language or self._config.ocr.ocr_language.value,
            self._config.target_language,
            provider=provider,
            no_cache=self._config.no_cache,
            write_artifacts=write_artifacts,
            run_path=run_path,
        )


def _sdk_config_summary(
    config: SdkConfig,
    document_name: str,
    write_artifacts: bool,
) -> dict[str, object]:
    """Build public run settings for persisted metadata without secrets."""
    def llm_summary(value: LlmConfig | None) -> dict[str, object] | None:
        """Return public model settings when a rendering model is configured."""
        return None if value is None else value.public_settings

    return {
        "document": {
            "name": document_name,
            "sourceLanguage": config.source_language or config.ocr.ocr_language.value,
            "targetLanguage": config.target_language,
        },
        "noCache": config.no_cache,
        "writeArtifacts": write_artifacts,
        "ocr": {
            "provider": config.ocr_provider.value,
            "language": config.ocr.ocr_language.value,
            "dpi": config.ocr.ocr_dpi.name.casefold(),
            "llm": config.ocr.llm_ocr.public_settings,
        },
        "translation": {
            "provider": config.translation_provider.value,
            **config.translation.public_settings,
        },
        "text2pdf": {
            "llm": llm_summary(config.text2pdf.llm),
            "layout": llm_summary(config.text2pdf.layout),
            "fontSelection": llm_summary(config.text2pdf.font_selection),
            "preserveStyle": config.text2pdf.preserve_style,
            "fontFamily": config.text2pdf.font_family,
            "fontSize": config.text2pdf.font_size,
        },
    }
