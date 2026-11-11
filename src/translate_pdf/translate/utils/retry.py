_CONTEXT_ERROR_MARKERS = (
    "context_length_exceeded",
    "context length",
    "context window",
    "maximum context",
    "too many tokens",
    "prompt is too long",
    "prompt too long",
    "input token count",
    "input length",
    "maximum sequence length",
    "num_ctx",
    "request too large",
    "payload too large",
)

_OUTPUT_REPETITION_ERROR_MARKERS = (
    "token repeat limit reached",
    "repetition limit reached",
)


def is_context_window_error(error: Exception) -> bool:
    message = str(error)
    provider_message = getattr(error, "message", None)
    if isinstance(provider_message, str):
        message += " " + provider_message
    message = message.casefold()
    error_type = type(error).__name__.casefold()
    status_code: object = getattr(error, "status_code", None)
    has_context_error_type = "context" in error_type and any(
        marker in error_type for marker in ("window", "limit", "length")
    )
    return (
        status_code == 413
        or has_context_error_type
        or any(marker in message for marker in _CONTEXT_ERROR_MARKERS)
    )


def is_output_repetition_error(error: Exception) -> bool:
    message = str(error)
    provider_message = getattr(error, "message", None)
    if isinstance(provider_message, str):
        message += " " + provider_message
    message = message.casefold()
    return any(marker in message for marker in _OUTPUT_REPETITION_ERROR_MARKERS)
