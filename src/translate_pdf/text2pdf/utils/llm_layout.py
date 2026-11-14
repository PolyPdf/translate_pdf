import base64
import json
import logging

import pymupdf

from ...ocr2pdf.model.metadata import BoundingBox, PageMetadata
from ...shared.document.model.document_type import DocumentType
from ...shared.litellm.model.llm_config import LlmConfig
from ...shared.litellm.utils.completion import complete
from ...translate.model.metadata import TranslatedPageMetadata
from ..model.constant import (
    LAYOUT_IMAGE_DPI,
    LAYOUT_MAX_ATTEMPTS,
    LAYOUT_PROMPT,
    PDF_POINTS_PER_REM,
)
from ..model.font_asset import FontAsset
from ..model.layout_placement import LayoutPlacement
from ..model.page_layout_validation_error import PageLayoutValidationError
from ..model.text2pdf_config import Text2PdfConfig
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
) -> list[LayoutPlacement]:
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
                }
            )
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
        item_id = item["id"]
        if isinstance(item_id, int):
            item["fontIndices"] = list(coverage[item_id])

    rect = page.rect
    bounds = BoundingBox(
        float(rect.x0), float(rect.y0), float(rect.width), float(rect.height)
    )
    pixmap = page.get_pixmap(dpi=LAYOUT_IMAGE_DPI, alpha=False)
    image_url = "data:image/png;base64," + base64.b64encode(
        pixmap.tobytes("png")
    ).decode("ascii")
    payload = {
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
    request_text = json.dumps(payload, ensure_ascii=False)
    schema = build_layout_response_format(len(fonts))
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
            raise RuntimeError(
                "Page layout response reached the model output token limit"
            )
        try:
            if (
                not response.choices
                or response.choices[0].finish_reason == "content_filter"
            ):
                raise ValueError("Page layout model did not return a usable answer")
            content = response.choices[0].message.content
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Page layout model returned empty text")
            placements = parse_layout_placements(
                content, expected_ids, bounds, len(fonts)
            )
            validate_layout_font_coverage(placements, coverage)
            return placements
        except (TypeError, ValueError) as error:
            if attempt == LAYOUT_MAX_ATTEMPTS:
                raise PageLayoutValidationError(
                    f"Page layout failed validation on page {ocr_page.page}: {error}"
                ) from error
            logger.warning(
                "Page layout rejected page: %s attempt: %s/%s reason: %s",
                ocr_page.page,
                attempt,
                LAYOUT_MAX_ATTEMPTS,
                error,
            )
            request_text = (
                json.dumps(payload, ensure_ascii=False)
                + f"\nCorrect this validation issue: {error}"
            )
    raise RuntimeError("Page layout attempts exhausted")
