from dataclasses import dataclass


@dataclass(frozen=True)
class CachedPdf:
    content: bytes
    sha256: bytes
    page_count: int
