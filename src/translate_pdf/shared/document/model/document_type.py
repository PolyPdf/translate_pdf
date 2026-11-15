from enum import StrEnum


class DocumentType(StrEnum):
    MANGA = "manga"

    @property
    def uses_visual_layout(self) -> bool:
        return True
