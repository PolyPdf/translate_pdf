import hashlib
import json
import logging
from typing import cast

import pymupdf

from ...ocr2pdf.model.metadata import BoundingBox, PageMetadata
from ...shared.database.utils.text2pdf_repository import (
    get_cached_text2pdf_layout,
    save_cached_text2pdf_layout,
)
from ...shared.document.model.document_type import DocumentType
from ...shared.image.utils.llm_image import render_llm_page_image
from ...shared.litellm.model.llm_config import LlmConfig
from ...shared.litellm.utils.completion import complete
from ...shared.litellm.utils.payload import compact_json
from ...translate.model.metadata import TranslatedPageMetadata
from ..model.constant import (
    LAYOUT_IMAGE_DPI,
    LAYOUT_MAX_ATTEMPTS,
    LAYOUT_PROMPT,
    PAGE_LAYOUT_CACHE_VERSION,
    PDF_POINTS_PER_REM,
)
from ..model.font_asset import FontAsset
from ..model.layout_placement import LayoutPlacement
from ..model.page_layout_response_limit_error import PageLayoutResponseLimitError
from ..model.page_layout_validation_error import PageLayoutValidationError
from ..model.text2pdf_config import Text2PdfConfig
from .box_font_size import uses_non_latin_script
from .font_coverage import build_font_coverage, validate_layout_font_coverage
from .layout_response import build_layout_response_format, parse_layout_placements

logger = logging.getLogger(__name__)


def evaluate_page_layout(
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    fonts: tuple[FontAsset, ...],
    config: Text2PdfConfig,
    document_type: DocumentType,
    llm_config: LlmConfig,
    *,
    layout_cache_enabled: bool = True,
) -> list[LayoutPlacement]:
    items, expected_ids = _collect_layout_items(ocr_page, translated_page)
    if not expected_ids:
        return []
    if not fonts:
        raise ValueError("Visual page lettering requires available font assets")
    coverage = build_font_coverage(
        fonts,
        {
            span_id: translated_page.text[span_id].translation.translation
            for span_id in expected_ids
        },
    )
    for item in items:
        item["fontIndices"] = list(coverage[cast(int, item["id"])])

    rect = page.rect
    bounds = BoundingBox(
        float(rect.x0), float(rect.y0), float(rect.width), float(rect.height)
    )
    image_url = render_llm_page_image(page, LAYOUT_IMAGE_DPI, model=llm_config.model)
    payload: dict[str, object] = {
        "document_type": document_type.value,
        "page": ocr_page.page,
        "page_width_points": rect.width,
        "page_height_points": rect.height,
        "padding_points": config.box_padding_rem * PDF_POINTS_PER_REM,
        "requested_font_size": config.font_size,
        "available_fonts": [
            {"index": index, "family": font.family, "style": font.style}
            for index, font in enumerate(fonts)
        ],
        "spans": items,
    }
    payload_text = compact_json(payload)
    schema = build_layout_response_format(
        len(fonts), fit_all_to_box=all(item["fitToBox"] for item in items)
    )
    cache_key = _layout_cache_key(image_url, payload, schema, llm_config, fonts)
    cached = _cached_layout_placements(
        cache_key,
        expected_ids,
        bounds,
        len(fonts),
        coverage,
        llm_config.model,
        ocr_page.page,
        layout_cache_enabled,
    )
    if cached is not None:
        return cached
    return _request_layout_placements(
        llm_config,
        image_url,
        payload_text,
        schema,
        cache_key,
        expected_ids,
        bounds,
        len(fonts),
        coverage,
        ocr_page.page,
        layout_cache_enabled,
    )


def _collect_layout_items(
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
) -> tuple[list[dict[str, object]], set[int]]:
    items: list[dict[str, object]] = []
    expected_ids: set[int] = set()
    for span_id, (source, translated) in enumerate(
        zip(ocr_page.text, translated_page.text, strict=True)
    ):
        if source.text != translated.translation.source_text:
            raise ValueError("OCR and translation source text do not match")
        if source.text.strip() and translated.translation.translation.strip():
            expected_ids.add(span_id)
            items.append(
                {
                    "id": span_id,
                    "source_text": source.text,
                    "translated_text": translated.translation.translation,
                    "fitToBox": uses_non_latin_script(source.text)
                    or uses_non_latin_script(translated.translation.translation),
                }
            )
    return items, expected_ids


def _cached_layout_placements(
    cache_key: bytes,
    expected_ids: set[int],
    bounds: BoundingBox,
    font_count: int,
    coverage: dict[int, tuple[int, ...]],
    model: str,
    page_number: int,
    cache_enabled: bool,
) -> list[LayoutPlacement] | None:
    cached_response = (
        get_cached_text2pdf_layout(cache_key) if cache_enabled else None
    )
    if cached_response is not None:
        try:
            placements = parse_layout_placements(
                json.dumps(cached_response, ensure_ascii=False),
                expected_ids,
                bounds,
                font_count,
            )
            validate_layout_font_coverage(placements, coverage)
        except (TypeError, ValueError) as error:
            logger.warning(
                "Page layout cache ignored page: %s model: %s error_type: %s",
                page_number,
                model,
                type(error).__name__,
            )
        else:
            logger.info(
                "Page layout cache hit page: %s model: %s",
                page_number,
                model,
            )
            return placements
    return None


def _request_layout_placements(
    llm_config: LlmConfig,
    image_url: str,
    payload_text: str,
    schema: dict[str, object],
    cache_key: bytes,
    expected_ids: set[int],
    bounds: BoundingBox,
    font_count: int,
    coverage: dict[int, tuple[int, ...]],
    page_number: int,
    cache_enabled: bool,
) -> list[LayoutPlacement]:
    request_text = payload_text
    for attempt in range(1, LAYOUT_MAX_ATTEMPTS + 1):
        response = complete(
            llm_config,
            [
                {"role": "system", "content": LAYOUT_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": request_text},
                        {"type": "image_url", "image_url": {"url": image_url}},
                    ],
                },
            ],
            schema,
            disable_thinking=True,
        )
        if response.choices and response.choices[0].finish_reason in {
            "length",
            "max_tokens",
        }:
            raise PageLayoutResponseLimitError(
                "Page layout response reached the model output token limit"
            )
        try:
            if (
                not response.choices
                or response.choices[0].finish_reason == "content_filter"
            ):
                raise ValueError("Page layout model did not return a usable answer")
            content = response.choices[0].message.content
            placements, response_payload = _parse_layout_content(
                content,
                expected_ids,
                bounds,
                font_count,
                coverage,
            )
            if not cache_enabled:
                return placements
            return _store_layout_placements(
                cache_key,
                response_payload,
                expected_ids,
                bounds,
                font_count,
                coverage,
                page_number,
                llm_config.model,
            )
        except (TypeError, ValueError) as error:
            if attempt == LAYOUT_MAX_ATTEMPTS:
                raise PageLayoutValidationError(
                    f"Page layout failed validation on page {page_number}: {error}"
                ) from error
            logger.warning(
                "Page layout rejected page: %s attempt: %s/%s reason: %s",
                page_number,
                attempt,
                LAYOUT_MAX_ATTEMPTS,
                error,
            )
            request_text = f"{payload_text}\nCorrect this validation issue: {error}"
    raise RuntimeError("Page layout attempts exhausted")


def _parse_layout_content(
    content: object,
    expected_ids: set[int],
    bounds: BoundingBox,
    font_count: int,
    coverage: dict[int, tuple[int, ...]],
) -> tuple[list[LayoutPlacement], dict[str, object]]:
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Page layout model returned empty text")
    placements = parse_layout_placements(content, expected_ids, bounds, font_count)
    validate_layout_font_coverage(placements, coverage)
    response_payload: object = json.loads(content)
    if not isinstance(response_payload, dict):
        raise TypeError("Page layout response must be a JSON object")
    return placements, cast(dict[str, object], response_payload)


def _store_layout_placements(
    cache_key: bytes,
    response_payload: dict[str, object],
    expected_ids: set[int],
    bounds: BoundingBox,
    font_count: int,
    coverage: dict[int, tuple[int, ...]],
    page_number: int,
    model: str,
) -> list[LayoutPlacement]:
    stored_response = save_cached_text2pdf_layout(cache_key, response_payload)
    placements = parse_layout_placements(
        json.dumps(stored_response, ensure_ascii=False),
        expected_ids,
        bounds,
        font_count,
    )
    validate_layout_font_coverage(placements, coverage)
    logger.info("Page layout cache stored page: %s model: %s", page_number, model)
    return placements


def _layout_cache_key(
    image_url: str,
    payload: dict[str, object],
    response_format: dict[str, object],
    llm_config: LlmConfig,
    fonts: tuple[FontAsset, ...],
) -> bytes:
    identity: dict[str, object] = {
        "version": PAGE_LAYOUT_CACHE_VERSION,
        "model": llm_config.public_settings,
        "temperature": 0,
        "prompt": LAYOUT_PROMPT,
        "payload": payload,
        "response_format": response_format,
        "image_sha256": hashlib.sha256(image_url.encode("utf-8")).hexdigest(),
        "fonts": [
            {
                "family": font.family,
                "style": font.style,
                "sha256": font.sha256,
            }
            for font in fonts
        ],
    }
    serialized = json.dumps(
        identity, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(serialized.encode("utf-8")).digest()
