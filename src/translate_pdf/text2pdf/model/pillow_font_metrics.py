from typing import Protocol


class PillowFontMetrics(Protocol):
    def getlength(self, text: str) -> float: ...

    def getmetrics(self) -> tuple[int, int]: ...
