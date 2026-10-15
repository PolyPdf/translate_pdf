from typing import TypedDict


class StepRun(TypedDict):
    step: str
    success: str
    status: str
    errorList: list[str]
    artifacts: list[str]


class RunMetadata(TypedDict):
    success: str
    status: str
    errorList: list[str]
    steps: list[StepRun]
