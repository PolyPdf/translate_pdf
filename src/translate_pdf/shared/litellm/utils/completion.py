import json

import litellm
from litellm.types.llms.openai import AllMessageValues

from ..model.completion_options import CompletionOptions
from ..model.llm_config import LlmConfig


def complete(
    config: LlmConfig,
    messages: list[AllMessageValues],
    response_format: dict[str, object],
    *,
    disable_thinking: bool = False,
) -> litellm.ModelResponse:
    """Make a stateless request, leaving omitted token limits to the provider."""
    if response_format.get("type") == "json_schema":
        messages = [
            *messages,
            {
                "role": "user",
                "content": "Return JSON matching this schema:\n"
                + json.dumps(response_format["json_schema"], ensure_ascii=False),
            },
        ]
    options: CompletionOptions = {}
    if config.max_output_tokens is not None:
        options["max_tokens"] = config.max_output_tokens
    if config.model.startswith(("ollama/", "ollama_chat/")):
        if config.context_window_tokens is not None:
            options["num_ctx"] = config.context_window_tokens
        if disable_thinking:
            options["think"] = False
    elif config.model.startswith("deepseek/"):
        if disable_thinking:
            options["thinking"] = {"type": "disabled"}
        if response_format.get("type") == "json_schema":
            # DeepSeek Chat Completions supports JSON mode, not JSON Schema.
            # Include the schema as instructions and retain step-level validation.
            response_format = {"type": "json_object"}

    response = litellm.completion(
        model=config.model,
        api_base=config.resolved_api_base,
        api_key=config.api_key,
        messages=messages,
        response_format=response_format,
        temperature=0,
        stream=False,
        num_retries=0,
        drop_params=True,
        **options,
    )
    if not isinstance(response, litellm.ModelResponse):
        raise TypeError("The LLM provider returned an unexpected response type")
    return response


def count_tokens(model: str, text: str) -> int:
    return int(litellm.token_counter(model=model, text=text))
