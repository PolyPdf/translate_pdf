from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import replace
from math import isfinite
from typing import cast

from litellm.exceptions import APIError

from ...shared.litellm.model.llm_config import LlmConfig
from ...shared.litellm.utils.completion import complete
from ...shared.litellm.utils.payload import compact_json
from ..model.constant import FONT_SELECTION_PROMPT
from ..model.font_asset import FontAsset
from ..model.font_recommendation import FontRecommendation
from ..model.text2pdf_config import Text2PdfConfig
from ..model.text_line import TextLine

logger = logging.getLogger(__name__)
FONT_EVALUATION_BATCH_SIZE = 32


def resolve_font_llm_config(
    config: Text2PdfConfig,
    translation_config: LlmConfig,
) -> LlmConfig:
    if config.font_selection is not None:
        return config.font_selection
    if config.llm is not None:
        return config.llm
    if (
        config.font_selection_model is None
        or config.font_selection_model == translation_config.model
    ):
        return replace(
            translation_config,
            api_base=config.font_selection_api_base or translation_config.api_base,
        )
    return LlmConfig(
        model=config.font_selection_model,
        api_base=config.font_selection_api_base,
    )


def evaluate_page_fonts(
    page_number: int,
    page_width: float,
    page_height: float,
    lines: Sequence[TextLine],
    fonts: Sequence[FontAsset],
    *,
    llm_config: LlmConfig,
) -> dict[int, FontRecommendation]:
    if not lines or not fonts:
        return {}

    allowed_families = {font.family.casefold(): font.family for font in fonts}
    recommendations: dict[int, FontRecommendation] = {}
    for batch_start in range(0, len(lines), FONT_EVALUATION_BATCH_SIZE):
        batch = lines[batch_start : batch_start + FONT_EVALUATION_BATCH_SIZE]
        response = _request_font_choices(
            page_number,
            page_width,
            page_height,
            batch,
            batch_start,
            fonts,
            llm_config=llm_config,
        )
        if response is None:
            continue
        for line_id, recommendation in _parse_recommendations(
            response, allowed_families
        ).items():
            if batch_start <= line_id < batch_start + len(batch):
                recommendations[line_id] = recommendation
    return recommendations


def _request_font_choices(
    page_number: int,
    page_width: float,
    page_height: float,
    lines: Sequence[TextLine],
    line_id_offset: int,
    fonts: Sequence[FontAsset],
    *,
    llm_config: LlmConfig,
) -> str | None:
    request_payload = {
        "page": page_number,
        "page_width": page_width,
        "page_height": page_height,
        "available_fonts": [
            {"family": font.family, "style": font.style} for font in fonts
        ],
        "lines": [
            {
                "line_id": line_id_offset + line_index,
                "source_font_family": line.font_family,
                "average_source_font_size": line.font_size,
                "box_x": line.bounding_box.x,
                "box_y": line.bounding_box.y,
                "box_width": line.bounding_box.width,
                "box_height": line.bounding_box.height,
                "source_text": line.source_text[:160],
                "translated_text": line.translated_text[:160],
            }
            for line_index, line in enumerate(lines)
        ],
    }
    try:
        response = complete(
            llm_config,
            [
                {"role": "system", "content": FONT_SELECTION_PROMPT},
                {
                    "role": "user",
                    "content": compact_json(request_payload),
                },
            ],
            response_format={"type": "json_object"},
        )
    except (APIError, OSError, RuntimeError, TypeError, ValueError) as error:
        logger.warning("Font evaluation request failed (%s)", type(error).__name__)
        return None

    if not response.choices:
        logger.warning(
            "Font evaluation returned an empty response on page %s", page_number
        )
        return None
    content = response.choices[0].message.content
    if not isinstance(content, str):
        logger.warning(
            "Font evaluation returned invalid content on page %s", page_number
        )
        return None
    return content


def _parse_recommendations(
    content: str,
    allowed_families: dict[str, str],
) -> dict[int, FontRecommendation]:
    try:
        payload: object = json.loads(content)
    except json.JSONDecodeError:
        logger.warning("Font evaluation returned invalid JSON")
        return {}
    if not isinstance(payload, dict):
        logger.warning("Font evaluation JSON did not contain an object")
        return {}
    raw_lines: object = cast(dict[str, object], payload).get("lines")
    if not isinstance(raw_lines, list):
        logger.warning("Font evaluation JSON did not contain line choices")
        return {}

    recommendations: dict[int, FontRecommendation] = {}
    for raw_line in raw_lines:
        if not isinstance(raw_line, dict):
            continue
        item = cast(dict[str, object], raw_line)
        line_id = item.get("line_id")
        family = item.get("font_family")
        scale = item.get("font_size_scale")
        if (
            isinstance(line_id, bool)
            or not isinstance(line_id, int)
            or not isinstance(family, str)
            or isinstance(scale, bool)
            or not isinstance(scale, (int, float))
            or not isfinite(scale)
            or not 0.65 <= scale <= 1.15
        ):
            continue
        canonical_family = allowed_families.get(family.casefold())
        if canonical_family is None:
            continue
        recommendations[line_id] = FontRecommendation(
            family=canonical_family,
            font_size_scale=float(scale),
        )
    return recommendations
