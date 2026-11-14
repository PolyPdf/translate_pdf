from enum import StrEnum


class DocumentType(StrEnum):
    DEFAULT = "default"
    BOOK = "book"
    COMIC = "comic"
    MANGA = "manga"
    MANHWA = "manhwa"

    @property
    def uses_visual_layout(self) -> bool:
        return self in {DocumentType.COMIC, DocumentType.MANGA, DocumentType.MANHWA}
