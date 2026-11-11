from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    id: int
    language_tag: str
    language_name: str
