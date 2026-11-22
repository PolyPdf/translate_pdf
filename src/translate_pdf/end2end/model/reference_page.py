from dataclasses import dataclass


@dataclass(frozen=True)
class ReferencePage:
    source: str
    translations: tuple[str, ...]
    required_terms: tuple[str, ...] = ()
