from typing import TypedDict


class CompletionOptions(TypedDict, total=False):
    max_tokens: int
    num_ctx: int
    think: bool
    thinking: dict[str, str]
