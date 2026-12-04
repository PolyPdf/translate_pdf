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
    stack, origin = _stack_details(error)
    return Text2PdfError(
        _failure_reason(error, origin),
        phase=phase,
        error_type=type(error).__name__,
        page=page,
        model=model,
        stack=stack,
    )


def _stack_details(error: Exception) -> tuple[tuple[str, ...], str]:
    stack: list[str] = []
    origin = ""
    for frame, line in walk_tb(error.__traceback__):
        module = frame.f_globals.get("__name__")
        origin = module if isinstance(module, str) else "unknown"
        stack.append(f"{origin}.{frame.f_code.co_name}:{line}")
    return tuple(stack), origin


def _failure_reason(error: Exception, origin: str) -> str:
    if _has_controlled_message(error, origin):
        return str(error) or _unexpected_failure_reason()
    if origin == "litellm.litellm_core_utils.get_llm_provider_logic":
        return _provider_resolution_reason()
    if isinstance(error, OSError):
        return f"File operation failed (errno: {error.errno})"
    return _external_failure_reason(error)


def _has_controlled_message(error: Exception, origin: str) -> bool:
    return isinstance(error, PageLayoutValidationError) or (
        type(error) in (ValueError, TypeError, RuntimeError)
        and origin.startswith("translate_pdf.")
    )


def _unexpected_failure_reason() -> str:
    return "Unexpected failure; use the recorded stack to locate the failing operation"


def _provider_resolution_reason() -> str:
    return (
        "LiteLLM could not resolve the model provider; check the provider prefix "
        "in the model setting, for example ollama_chat/gemma3:12b or "
        "deepseek/deepseek-flash. See https://docs.litellm.ai/docs/providers"
    )


def _external_failure_reason(error: Exception) -> str:
    status = getattr(error, "status_code", None)
    if isinstance(status, int) and not isinstance(status, bool):
        return f"LLM request failed (HTTP {status}); check the model, image support, API key and provider limits"
    sqlstate = getattr(error, "pgcode", None)
    if isinstance(sqlstate, str) and len(sqlstate) == 5 and sqlstate.isalnum():
        return f"Database operation failed (SQLSTATE {sqlstate})"
    return _unexpected_failure_reason()
