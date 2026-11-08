from abc import ABC, abstractmethod


class TranslationProvider(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        raise NotImplementedError("Translation providers must implement name")

    @property
    @abstractmethod
    def model(self) -> str:
        raise NotImplementedError("Translation providers must implement model")

    @property
    @abstractmethod
    def context_window_tokens(self) -> int:
        raise NotImplementedError(
            "Translation providers must implement context_window_tokens"
        )

    @property
    @abstractmethod
    def max_output_tokens(self) -> int:
        raise NotImplementedError(
            "Translation providers must implement max_output_tokens"
        )

    @property
    @abstractmethod
    def cache_identity(self) -> bytes:
        raise NotImplementedError(
            "Translation providers must implement cache_identity"
        )

    @abstractmethod
    def translate_batch(
        self,
        page_number: int,
        spans: dict[int, str],
        prompt: str,
    ) -> dict[int, str]:
        raise NotImplementedError(
            "Translation providers must implement translate_batch"
        )
