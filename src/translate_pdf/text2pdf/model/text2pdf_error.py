class Text2PdfError(RuntimeError):
    """A failure described without document contents or provider payloads."""

    def __init__(
        self,
        reason: str,
        *,
        phase: str,
        error_type: str,
        page: int | None,
        model: str | None,
        stack: tuple[str, ...],
    ) -> None:
        self.reason = reason
        self.phase = phase
        self.error_type = error_type
        self.page = page
        self.model = model
        self.stack = stack
        context = f"phase: {phase}"
        if page is not None:
            context += f" page: {page}"
        if model is not None:
            context += f" model: {model}"
        location = f" location: {stack[-1]}" if stack else ""
        super().__init__(
            f"{context} error_type: {error_type} reason: {reason}{location}"
        )

    @property
    def details(self) -> dict[str, object]:
        return {
            "phase": self.phase,
            "page": self.page,
            "model": self.model,
            "error_type": self.error_type,
            "reason": self.reason,
            "stack": list(self.stack),
        }
