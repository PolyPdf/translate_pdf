"""Version 1 SDK translation result model."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TranslationResult:
    """Rendered PDF bytes and database identifiers produced by one call.

    Attributes:
        content: Complete translated PDF file bytes.
        page_count: Number of pages in the rendered PDF.
        document_id: PostgreSQL document ID for a newly processed input, or null
            when the result came from the final PDF cache.
        run_id: PostgreSQL processing run ID for a cache miss, or null on a hit.
        cache_hit: Whether the PDF was returned from the PostgreSQL cache.
    """

    content: bytes
    page_count: int
    document_id: int | None
    run_id: int | None
    cache_hit: bool
