from dataclasses import dataclass


@dataclass(frozen=True)
class TranslationPageSource:
    id: int
    page_number: int
