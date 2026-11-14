from traceback import walk_tb

from ..model.page_layout_validation_error import PageLayoutValidationError
from ..model.text2pdf_error import Text2PdfError


def describe_text2pdf_error(
    error: Exception,
    *,
    phase: str,
    page: int | None = None,
    model: str | None = None,
) -> Text2PdfError:
    if isinstance(error, Text2PdfError):
        return error
    stack: list[str] = []
    origin = ""
    for frame, line in walk_tb(error.__traceback__):
        module = frame.f_globals.get("__name__")
        origin = module if isinstance(module, str) else "unknown"
        stack.append(f"{origin}.{frame.f_code.co_name}:{line}")

    # Only our validation errors contain controlled messages. SDK/database
    # exceptions can echo request bodies, translated text, or credentials.
    reason = (
        "Unexpected failure; use the recorded stack to locate the failing operation"
    )
    if isinstance(error, PageLayoutValidationError) or (
        type(error) in (ValueError, TypeError, RuntimeError)
        and origin.startswith("translate_pdf.")
    ):
        reason = str(error) or reason
    elif origin == "litellm.litellm_core_utils.get_llm_provider_logic":
        reason = (
            "LiteLLM could not resolve the model provider; check the provider prefix "
            "in the model setting, for example ollama_chat/gemma3:12b or "
            "deepseek/deepseek-flash. See https://docs.litellm.ai/docs/providers"
        )
    elif isinstance(error, OSError):
        reason = f"File operation failed (errno: {error.errno})"
    else:
        status = getattr(error, "status_code", None)
        sqlstate = getattr(error, "pgcode", None)
        if isinstance(status, int) and not isinstance(status, bool):
            reason = f"LLM request failed (HTTP {status}); check the model, image support, API key and provider limits"
        elif isinstance(sqlstate, str) and len(sqlstate) == 5 and sqlstate.isalnum():
            reason = f"Database operation failed (SQLSTATE {sqlstate})"
    return Text2PdfError(
        reason,
        phase=phase,
        error_type=type(error).__name__,
        page=page,
        model=model,
        stack=tuple(stack),
    )
