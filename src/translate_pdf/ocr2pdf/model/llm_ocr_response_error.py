class LlmOcrResponseError(ValueError):
    """An invalid model response described without document content."""

    def __init__(
        self,
        reason: str,
        *,
        retryable: bool = True,
        fallbackable: bool = False,
    ) -> None:
        super().__init__(reason)
        self.retryable = retryable
        self.fallbackable = fallbackable
