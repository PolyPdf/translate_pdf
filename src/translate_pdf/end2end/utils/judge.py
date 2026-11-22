import json
from math import isfinite
from typing import cast

from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.shared.litellm.utils.completion import complete
from translate_pdf.shared.litellm.utils.payload import compact_json

from ..model.constant import JUDGE_PROMPT
from ..model.judgment import Judgment
from ..model.reference_page import ReferencePage


def judge_translation(
    config: LlmConfig, page: ReferencePage, candidate: str
) -> Judgment:
    response = complete(
        config,
        [
            {"role": "system", "content": JUDGE_PROMPT},
            {
                "role": "user",
                "content": compact_json(
                    {
                        "source": page.source,
                        "references": page.translations,
                        "candidate": candidate,
                    }
                ),
            },
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "translation_judgment",
                "strict": True,
                "schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "score": {"type": "number", "minimum": 0, "maximum": 100},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 100},
                        "reason": {"type": "string"},
                    },
                    "required": ["score", "confidence", "reason"],
                },
            },
        },
        disable_thinking=True,
    )
    if not response.choices or response.choices[0].finish_reason != "stop":
        raise ValueError("Judge did not return a completed response")
    content = response.choices[0].message.content
    if not isinstance(content, str):
        raise TypeError("Judge returned no JSON content")
    return parse_judgment(content)


def parse_judgment(content: str) -> Judgment:
    raw: object = json.loads(content)
    if not isinstance(raw, dict) or set(raw) != {"score", "confidence", "reason"}:
        raise ValueError("Judge response has invalid fields")
    values = cast(dict[str, object], raw)
    numbers: list[float] = []
    for key in ("score", "confidence"):
        value = values[key]
        if (
            isinstance(value, bool)
            or not isinstance(value, (float, int))
            or not isfinite(value)
            or not 0 <= value <= 100
        ):
            raise ValueError("Judge scores must be finite numbers between 0 and 100")
        numbers.append(float(value))
    reason = values["reason"]
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
        raise ValueError("Judge reason must contain 1-2000 characters")
    return Judgment(numbers[0], numbers[1], reason)
