from collections.abc import Sequence

from ...ocr2pdf.model.metadata import PageMetadata
from ...shared.model.translation import TranslationSpan
from ..model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
)


def _build_translated_page(
    page: PageMetadata,
    translations: dict[int, str],
    warnings: dict[int, str],
) -> TranslatedPageMetadata:
    return TranslatedPageMetadata(
        page=page.page,
        text=[
            TranslatedTextMetadata(
                translation=TextTranslationMetadata(
                    source_text=span.text,
                    translation=translations.get(index, span.text),
                    warning=warnings.get(index),
                ),
                font_family=span.font_family,
                font_size=span.font_size,
                bounding_box=span.bounding_box,
            )
            for index, span in enumerate(page.text)
        ],
    )


def _restore_cached_page(
    page: PageMetadata,
    span_translations: Sequence[TranslationSpan],
) -> TranslatedPageMetadata | None:
    expected_indices = list(range(len(page.text)))
    if [span["index"] for span in span_translations] != expected_indices:
        return None
    if any(
        source.text.strip() and not stored["translation"].strip()
        for source, stored in zip(page.text, span_translations, strict=True)
    ):
        return None
    translations = {
        int(span["index"]): str(span["translation"]) for span in span_translations
    }
    warnings = {
        int(span["index"]): str(span["warning"])
        for span in span_translations
        if span["warning"] is not None
    }
    return _build_translated_page(page, translations, warnings)


