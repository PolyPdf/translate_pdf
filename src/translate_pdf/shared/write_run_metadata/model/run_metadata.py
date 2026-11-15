from typing import NotRequired, TypedDict

from ...litellm.model.token_usage import TokenUsage


class StepRun(TypedDict):
    step: str
    durationSeconds: NotRequired[float]
    cachedPages: NotRequired[int]
    translatedPages: NotRequired[int]
    success: bool
    status: str
    errorList: list[str]
    artifacts: list[str]
    tokenUsage: TokenUsage


class RunMetadata(TypedDict):
    success: bool
    status: str
    errorList: list[str]
    artifacts: list[str]
    appConfig: dict[str, object]
    tokenUsage: TokenUsage
    steps: list[StepRun]
