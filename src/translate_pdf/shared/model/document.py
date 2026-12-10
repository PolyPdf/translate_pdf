from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Document:
    id: int
    file_name: str
    file_path: str | None
    file_sha256: bytes
    total_pages: int
    created_at: datetime
    updated_at: datetime
