import re
import unicodedata

_URL_PATTERN = re.compile(r"^(?:https?://|www\.)\S+$", re.IGNORECASE)
_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9]+(?:[_.:/#-][A-Za-z0-9]+)+$")


def find_unchanged_text_ids(
    source_spans: dict[int, str],
    translations: dict[int, str],
    source_language: str,
    target_language: str,
) -> set[int]:
    if source_language.casefold() == target_language.casefold():
        return set()

    unchanged: set[int] = set()
    for span_id, source_text in source_spans.items():
        normalized_source = unicodedata.normalize(
            "NFKC", " ".join(source_text.split())
        ).casefold()
        normalized_translation = unicodedata.normalize(
            "NFKC", " ".join(translations[span_id].split())
        ).casefold()
        if not normalized_source or normalized_source != normalized_translation:
            continue
        if not any(character.isalpha() for character in normalized_source):
            continue
        if _URL_PATTERN.fullmatch(normalized_source):
            continue
        if _IDENTIFIER_PATTERN.fullmatch(normalized_source):
            continue
        unchanged.add(span_id)
    return unchanged
