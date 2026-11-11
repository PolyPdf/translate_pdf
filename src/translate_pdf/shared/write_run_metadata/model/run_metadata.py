from typing import NotRequired, TypedDict


class StepRun(TypedDict):
    step: str
    durationSeconds: NotRequired[float]
    cachedPages: NotRequired[int]
    translatedPages: NotRequired[int]
    success: bool
    status: str
    errorList: list[str]
    artifacts: list[str]


class RunMetadata(TypedDict):
    success: bool
    status: str
    errorList: list[str]
    artifacts: list[str]
    steps: list[StepRun]
