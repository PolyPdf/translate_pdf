from typing import TypedDict

from .metadata import TextSpan


class PyMuPDFTextLine(TypedDict, total=False):
    spans: list[TextSpan]


class PyMuPDFTextBlock(TypedDict, total=False):
    lines: list[PyMuPDFTextLine]


class PyMuPDFTextPageData(TypedDict):
    blocks: list[PyMuPDFTextBlock]
