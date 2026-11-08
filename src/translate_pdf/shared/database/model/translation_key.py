from dataclasses import dataclass


@dataclass(frozen=True)
class TranslationKey:
    page_id: int
    language_id: int
    source_language: str
    source_sha256: bytes
    provider_sha256: bytes
    llm_model: str
    prompt_version: str
