import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from translate_pdf.ocr2pdf.model.ocr_language import OCRLanguage

from ..model.benchmark_case import BenchmarkCase, SampleStyle
from ..model.reference_page import ReferencePage
from .scoring import synonym_map, tokenize


def mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError("Expected a JSON object")
    return cast(dict[str, object], value)


def text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected non-empty text")
    return value


def entries(value: object) -> list[object]:
    if not isinstance(value, list):
        raise TypeError("Expected a JSON array")
    return cast(list[object], value)


def load_cases(manifest: Path) -> list[BenchmarkCase]:
    root = mapping(json.loads(manifest.read_text(encoding="utf-8")))
    cases: list[BenchmarkCase] = []
    for item in entries(root.get("cases")):
        raw = mapping(item)
        name = text(raw.get("name"))
        if re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name) is None:
            raise ValueError(
                "Case names must contain lowercase letters, digits, hyphens or underscores"
            )
        pdf = (manifest.parent / text(raw.get("pdf"))).resolve()
        if (
            not pdf.is_relative_to(manifest.parent.resolve())
            or pdf.suffix.lower() != ".pdf"
        ):
            raise ValueError("Input PDFs must be inside the case directory")
        pages: list[ReferencePage] = []
        for page in entries(raw.get("pages")):
            value = mapping(page)
            source = text(value.get("source"))
            translations = tuple(
                text(item) for item in entries(value.get("translations"))
            )
            if (
                not translations
                or not tokenize(source)
                or any(not tokenize(item) for item in translations)
            ):
                raise ValueError(
                    "Reference pages need source and expected translation words"
                )
            required = tuple(
                text(item) for item in entries(value.get("required_terms", []))
            )
            for term in required:
                if not tokenize(term) or not all(
                    _contains(reference, term) for reference in translations
                ):
                    raise ValueError(
                        "Required terms must occur in every accepted translation"
                    )
            pages.append(ReferencePage(source, translations, required))
        groups = tuple(
            tuple(text(word) for word in entries(group))
            for group in entries(raw.get("synonyms", []))
        )
        synonym_map(groups)
        if not pages:
            raise ValueError("A case needs at least one reference page")
        style = raw.get("style", "text")
        artwork_sha256 = raw.get("artwork_sha256")
        if artwork_sha256 is not None and (
            not isinstance(artwork_sha256, str)
            or re.fullmatch(r"[a-f0-9]{64}", artwork_sha256) is None
            or style not in {"manga", "manhwa"}
        ):
            raise ValueError("Comic artwork must reference a SHA-256 digest")
        if style not in (
            "text",
            "scanned",
            "scientific",
            "scientific-line",
            "scientific-bar",
            "manga",
            "manhwa",
            "vertical",
        ):
            raise ValueError("Unknown sample style")
        cases.append(
            BenchmarkCase(
                name,
                pdf,
                OCRLanguage(text(raw.get("source_language"))),
                tuple(pages),
                groups,
                cast(SampleStyle, style),
                artwork_sha256,
            )
        )
    if not cases or len({case.name for case in cases}) != len(cases):
        raise ValueError("A suite needs cases with unique names")
    return cases


def _contains(reference: str, term: str) -> bool:
    tokens, wanted = tokenize(reference), tokenize(term)
    return any(
        tokens[index : index + len(wanted)] == wanted for index in range(len(tokens))
    )


def select_cases(
    cases: Sequence[BenchmarkCase],
    *,
    sample_filename: str | None = None,
    case_names: tuple[str, ...] | None = None,
) -> list[BenchmarkCase]:
    if sample_filename is not None:
        if case_names is not None:
            raise ValueError("Select a PDF filename or case names, not both")
        matches = [
            case
            for case in cases
            if case.pdf.name.casefold() == sample_filename.strip().casefold()
        ]
        if not matches:
            raise ValueError("Selected PDF filename must exist in the manifest")
        return matches
    if case_names is None:
        return list(cases)
    selected = {name.strip().casefold() for name in case_names}
    available = {
        alias.casefold() for case in cases for alias in (case.name, case.pdf.name)
    }
    if not selected or not selected <= available:
        raise ValueError(
            "Selected sample names or PDF filenames must exist in the manifest"
        )
    return [
        case
        for case in cases
        if selected & {case.name.casefold(), case.pdf.name.casefold()}
    ]


def case_definition(case: BenchmarkCase) -> dict[str, object]:
    result: dict[str, object] = {
        "name": case.name,
        "source_language": case.source_language.value,
        "pages": [
            {
                "source": page.source,
                "translations": page.translations,
                "required_terms": page.required_terms,
            }
            for page in case.pages
        ],
        "synonyms": case.synonyms,
        "style": case.style,
    }
    if case.artwork_sha256 is not None:
        result["artwork_sha256"] = case.artwork_sha256
    return result
