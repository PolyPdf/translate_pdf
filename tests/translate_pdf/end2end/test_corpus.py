import pytest

from translate_pdf.end2end.utils.corpus import (
    case_definition,
    entries,
    load_cases,
    mapping,
    select_cases,
    text,
)
from translate_pdf.ocr2pdf.model.ocr_language import OCRLanguage

from .helpers import make_case, manifest_case, write_manifest


def test_type_helpers_reject_wrong_values() -> None:
    assert mapping({"a": 1}) == {"a": 1}
    assert entries([1]) == [1]
    assert text(" value ") == " value "
    with pytest.raises(TypeError):
        mapping([])
    with pytest.raises(TypeError):
        entries({})
    with pytest.raises(ValueError):
        text("  ")
    with pytest.raises(ValueError):
        text(1)


def test_load_case_and_select_aliases_and_definition(tmp_path) -> None:
    manifest = write_manifest(
        tmp_path,
        [manifest_case(synonyms=(("hola", "buenas"),), required_terms=("Hola",))],
    )
    (tmp_path / "sample.pdf").write_bytes(b"fixture")
    cases = load_cases(manifest)
    case = cases[0]
    assert case.source_language is OCRLanguage.ENGLISH
    assert select_cases(cases)[0] == case
    assert select_cases(cases, sample_filename="SAMPLE.PDF") == [case]
    assert select_cases(cases, case_names=("SAMPLE", "sample.pdf")) == [case]
    with pytest.raises(ValueError, match="or case names"):
        select_cases(cases, sample_filename="sample.pdf", case_names=("sample",))
    with pytest.raises(ValueError, match="must exist"):
        select_cases(cases, sample_filename="missing.pdf")
    with pytest.raises(ValueError, match="must exist"):
        select_cases(cases, case_names=())
    with pytest.raises(ValueError, match="must exist"):
        select_cases(cases, case_names=("missing",))
    definition = case_definition(case)
    assert definition["name"] == "sample"
    assert "artwork_sha256" not in definition
    assert definition["pages"][0]["required_terms"] == ("Hola",)


def test_artwork_case_definition_includes_digest(tmp_path) -> None:
    case = make_case(
        tmp_path,
        style="manga",
        artwork_sha256="a" * 64,
    )
    assert case_definition(case)["artwork_sha256"] == "a" * 64


@pytest.mark.parametrize(
    ("record", "message"),
    [
        (manifest_case(name="Bad Name"), "Case names"),
        (manifest_case(pdf="../outside.pdf"), "inside the case directory"),
        (manifest_case(pdf="sample.txt"), "inside the case directory"),
        (manifest_case(source="..."), "Reference pages"),
        (manifest_case(translations=()), "Reference pages"),
        (manifest_case(required_terms=("absent",)), "Required terms"),
        (manifest_case(synonyms=(("single",),)), "at least two"),
        (manifest_case(style="unknown"), "Unknown sample style"),
        (manifest_case(style="text", artwork_sha256="a" * 64), "SHA-256"),
        (manifest_case(style="manga", artwork_sha256="not-a-digest"), "SHA-256"),
        (manifest_case(source_language="unknown"), "'unknown' is not a valid OCRLanguage"),
        (manifest_case(pages=[]), "at least one reference page"),
        (manifest_case(pages=[{"source": "x", "translations": ["y"], "required_terms": ["!"]}]), "Required terms"),
    ],
)
def test_load_cases_rejects_invalid_case_records(tmp_path, record, message) -> None:
    manifest = write_manifest(tmp_path, [record])
    with pytest.raises((ValueError, TypeError), match=message):
        load_cases(manifest)


def test_load_cases_rejects_invalid_json_shapes_and_duplicates(tmp_path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(TypeError, match="JSON object"):
        load_cases(path)
    path.write_text('{"cases":{}}', encoding="utf-8")
    with pytest.raises(TypeError, match="JSON array"):
        load_cases(path)
    (tmp_path / "sample.pdf").write_bytes(b"fixture")
    path = write_manifest(tmp_path, [manifest_case(), manifest_case()])
    with pytest.raises(ValueError, match="unique"):
        load_cases(path)
    path = write_manifest(tmp_path, [])
    with pytest.raises(ValueError, match="unique"):
        load_cases(path)
