from dataclasses import dataclass


@dataclass(frozen=True)
class RenderedPdf:
    content: bytes
    page_count: int
