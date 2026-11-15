from typing import TypedDict


class TokenUsage(TypedDict):
    promptTokens: int
    completionTokens: int
    totalTokens: int
    calls: int
    reportedCalls: int
