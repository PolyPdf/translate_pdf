import json
from typing import cast

from ...shared.litellm.utils.payload import compact_json
from ..model.translation_response_error import TranslationResponseError


def serialize_translation_request(page_number: int, spans: dict[int, str]) -> str:
    return compact_json({"page": page_number, "spans": spans})


def build_translation_response_format(span_ids: set[int]) -> dict[str, object]:
    keys = [str(span_id) for span_id in sorted(span_ids)]
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "page_translations",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "translations": {
                        "type": "object",
                        "properties": {key: {"type": "string"} for key in keys},
                        "required": keys,
                        "additionalProperties": False,
                    },
                },
                "required": ["translations"],
                "additionalProperties": False,
            },
        },
    }


def parse_translations(content: str, expected_ids: set[int]) -> dict[int, str]:
    normalized_content = content.strip().removeprefix("\ufeff").strip()
    if normalized_content.startswith("```"):
        opening, separator, remainder = normalized_content.partition("\n")
        if (
            separator
            and opening.strip().casefold() in {"```", "```json"}
            and remainder.endswith("```")
        ):
            normalized_content = remainder[:-3].strip()
    payload: object = json.loads(
        normalized_content, object_pairs_hook=_unique_entries
    )
    if not isinstance(payload, dict):
        raise TypeError("Translation response must be a JSON object")
    entries = cast(dict[str, object], payload).get("translations")
    if not isinstance(entries, dict):
        raise TypeError("Translation response must contain a translations object")
    values = cast(dict[str, object], entries)
    if not values.keys() <= {str(span_id) for span_id in expected_ids}:
        raise ValueError("Translation response IDs do not match the page's spans")

    translations: dict[int, str] = {}
    for span_id in expected_ids:
        translation = values.get(str(span_id))
        if isinstance(translation, str) and translation.strip():
            translations[span_id] = translation
    if translations.keys() != expected_ids:
        raise TranslationResponseError(
            "invalid or incomplete translation JSON", translations=translations
        )
    return translations


def _unique_entries(entries: list[tuple[str, object]]) -> dict[str, object]:
    values: dict[str, object] = {}
    for key, value in entries:
        if key in values:
            raise ValueError("Translation response contains duplicate object keys")
        values[key] = value
    return values
