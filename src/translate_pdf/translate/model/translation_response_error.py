class TranslationResponseError(ValueError):
    def __init__(
        self,
        reason: str,
        *,
        translations: dict[int, str] | None = None,
        retryable: bool = True,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.translations = dict(translations) if translations is not None else {}
        self.retryable = retryable
