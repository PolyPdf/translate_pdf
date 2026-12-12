import logging
from collections.abc import Generator, Sequence
from pathlib import Path

import pymupdf
from litellm import ModelResponse

from ....shared.image.utils.llm_image import render_llm_page_image
from ....shared.litellm.utils.completion import complete
from ...model.constant import (
    LLM_OCR_MAX_RESPONSE_ATTEMPTS,
    LLM_OCR_SYSTEM_PROMPT,
    LLM_OCR_USER_PROMPT,
)
from ...model.llm_ocr_config import LlmOcrConfig
from ...model.llm_ocr_response_error import LlmOcrResponseError
from ...model.metadata import BoundingBox, TextMetadata
from ...model.ocr_config import OCRConfig
from ...model.ocr_result import OcrResult
from ...utils.llm_ocr_response import (
    build_llm_ocr_response_format,
    parse_llm_ocr_response,
)
from ...utils.pdf_runtime import pdf_runtime
from ..ocr_provider import OcrProvider
from ..rapidocr.rapidocr_provider import RapidOCRProvider

logger = logging.getLogger(__name__)


class LlmOcrProvider(OcrProvider):
    """Read pages serially, with fresh messages and one image per request."""

    def __init__(self, config: LlmOcrConfig) -> None:
        self._config = config

    @property
    def name(self) -> str:
        return "llm_ocr"

    def get_page_count(self, input_path: Path) -> int:
        with pymupdf.open(input_path) as document:
            return document.page_count

    def extract_pages(
        self,
        input_path: Path,
        ocr_config: OCRConfig,
        page_numbers: Sequence[int] | None = None,
    ) -> Generator[OcrResult]:
        with pymupdf.open(input_path) as document:
            page_indices = (
                range(document.page_count)
                if page_numbers is None
                else (page_number - 1 for page_number in page_numbers)
            )
            for page_index in page_indices:
                if not 0 <= page_index < document.page_count:
                    raise ValueError("Requested OCR page is outside the PDF")
                page_number = page_index + 1
                logger.info(
                    "LLM OCR started page: %s provider: %s model: %s "
                    "context_scope: page context_window_tokens: %s "
                    "max_output_tokens: %s",
                    page_number,
                    self.name,
                    self._config.model,
                    self._config.context_window_tokens,
                    self._config.max_output_tokens,
                )
                yield self._extract_page(
                    document.load_page(page_index), page_number, ocr_config
                )

    def extract_pages_for_numbers(
        self,
        input_path: Path,
        ocr_config: OCRConfig,
        page_numbers: Sequence[int],
    ) -> Generator[OcrResult]:
        yield from self.extract_pages(input_path, ocr_config, page_numbers)

    def _extract_page(
        self,
        page: pymupdf.Page,
        page_number: int,
        ocr_config: OCRConfig,
    ) -> OcrResult:
        image_url, bounding_box = self._render_page_image(
            page, ocr_config, self._config.model
        )
        try:
            metadata = self._read_image(
                image_url,
                ocr_config.ocr_language.ocr_code,
                bounding_box,
                page_number,
            )
        except LlmOcrResponseError as error:
            if not error.fallbackable:
                raise
            logger.warning(
                "LLM OCR response fallback page: %s model: %s provider: rapidocr "
                "reason: %s",
                page_number,
                self._config.model,
                error,
            )
            try:
                fallback = RapidOCRProvider().extract_page(page, ocr_config)
            except (
                AssertionError,
                ImportError,
                IndexError,
                KeyError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
                pymupdf.mupdf.FzErrorBase,
            ) as fallback_error:
                raise LlmOcrResponseError(
                    "LLM OCR response was invalid and RapidOCR fallback failed "
                    f"error_type: {type(fallback_error).__name__}",
                    retryable=False,
                ) from error
            if not fallback.metadata:
                raise LlmOcrResponseError(
                    "LLM OCR response was invalid and RapidOCR fallback returned no text",
                    retryable=False,
                ) from error
            logger.info(
                "OCR fallback completed page: %s provider: rapidocr spans: %s",
                page_number,
                len(fallback.metadata),
            )
            return OcrResult(
                page_number=page_number,
                text=fallback.text,
                metadata=fallback.metadata,
                ocr_attempted=fallback.ocr_attempted,
                native_fallback=fallback.native_fallback,
            )
        return OcrResult(
            page_number=page_number,
            text=_build_page_text(metadata),
            metadata=metadata,
            ocr_attempted=True,
        )

    @staticmethod
    def _render_page_image(
        page: pymupdf.Page,
        ocr_config: OCRConfig,
        model: str | None = None,
    ) -> tuple[str, BoundingBox]:
        with pdf_runtime():
            image_url = render_llm_page_image(
                page, ocr_config.ocr_dpi.value, model=model
            )
            rect = page.rect
        return (
            image_url,
            BoundingBox(
                x=float(rect.x0),
                y=float(rect.y0),
                width=float(rect.width),
                height=float(rect.height),
            ),
        )

    def _read_image(
        self,
        image_url: str,
        language: str,
        page_bounds: BoundingBox,
        page_number: int,
    ) -> list[TextMetadata]:
        correction = ""
        for attempt in range(1, LLM_OCR_MAX_RESPONSE_ATTEMPTS + 1):
            response = self._request_image(image_url, language, page_bounds, correction)
            try:
                return _parse_image_response(response, page_bounds)
            except LlmOcrResponseError as error:
                if not error.retryable or attempt == LLM_OCR_MAX_RESPONSE_ATTEMPTS:
                    raise LlmOcrResponseError(
                        f"LLM OCR failed page: {page_number} model: {self._config.model} "
                        f"attempt: {attempt}/{LLM_OCR_MAX_RESPONSE_ATTEMPTS} "
                        f"reason: {error}",
                        retryable=False,
                        fallbackable=error.retryable,
                    ) from error
                correction = f"\nCorrect this validation issue: {error}"
                logger.warning(
                    "LLM OCR response rejected page: %s model: %s attempt: %s/%s "
                    "reason: %s; retrying with the OCR schema",
                    page_number,
                    self._config.model,
                    attempt,
                    LLM_OCR_MAX_RESPONSE_ATTEMPTS,
                    error,
                )
        raise RuntimeError("LLM OCR response attempts exhausted")

    def _request_image(
        self,
        image_url: str,
        language: str,
        page_bounds: BoundingBox,
        correction: str,
    ) -> ModelResponse:
        # Construct every request from this page only, including retries.
        # Keep previous page images and responses out of the model's messages.
        response_format = build_llm_ocr_response_format()
        request_prompt = LLM_OCR_USER_PROMPT.format(
            language=language,
            page_width=page_bounds.width,
            page_height=page_bounds.height,
        )
        return complete(
            self._config,
            [
                {"role": "system", "content": LLM_OCR_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": request_prompt + correction,
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": image_url},
                        },
                    ],
                },
            ],
            response_format=response_format,
            disable_thinking=True,
        )


def _parse_image_response(
    response: ModelResponse,
    page_bounds: BoundingBox,
) -> list[TextMetadata]:
    if not response.choices:
        raise LlmOcrResponseError("model returned no choices")
    choice = response.choices[0]
    if choice.finish_reason in {"length", "max_tokens"}:
        raise LlmOcrResponseError(
            "response reached the output token limit; increase "
            "ocr.llm_ocr.max_output_tokens",
            retryable=False,
        )
    if choice.finish_reason == "content_filter":
        raise LlmOcrResponseError("model filtered the response", retryable=False)
    content = choice.message.content
    if not isinstance(content, str) or not content.strip():
        raise LlmOcrResponseError("model returned no final answer")
    try:
        return parse_llm_ocr_response(content, page_bounds)
    except (TypeError, ValueError) as error:
        raise LlmOcrResponseError(str(error)) from error


def _build_page_text(metadata: list[TextMetadata]) -> str:
    return "\n".join(span.text for span in metadata) + ("\n" if metadata else "")
