from io import BytesIO
from typing import Self

import pymupdf
import pytest
from PIL import Image

from translate_pdf.end2end.model.benchmark_case import SampleStyle
from translate_pdf.end2end.utils import dev_mode, sample_artwork, samples
from translate_pdf.end2end.utils.samples import (
    _comic,
    _illustrated_comic,
    _textbox,
    _vertical,
    build_sample_pdf,
)
from translate_pdf.end2end.utils.scientific_papers import (
    _box,
    _flow,
    render_scientific_paper,
)

from .helpers import make_case


def test_dev_mode_reads_only_project_dotenv(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    env_file = tmp_path / ".env"
    monkeypatch.setattr(dev_mode, "DEV_ENV_PATH", env_file)
    monkeypatch.setenv("DEV_MODE", "True")
    with pytest.raises(dev_mode.End2EndSetupError):
        dev_mode.require_dev_mode()
    env_file.write_text("DEV_MODE=false\nDEV_MODE=TrUe # enabled\n", encoding="utf-8")
    dev_mode.require_dev_mode()
    env_file.write_text("DEV_MODE=1\n", encoding="utf-8")
    with pytest.raises(dev_mode.End2EndSetupError):
        dev_mode.require_dev_mode()


def test_artwork_database_round_trip_and_integrity(monkeypatch: pytest.MonkeyPatch) -> None:
    class Cursor:
        def __init__(self) -> None:
            self.row: tuple[bytes] | None = None
            self.calls: list[tuple[str, tuple[object, ...]]] = []

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, statement: str, values: tuple[object, ...]) -> None:
            self.calls.append((statement, values))

        def fetchone(self) -> tuple[bytes] | None:
            return self.row

    class Connection:
        def __init__(self, cursor: Cursor) -> None:
            self.value = cursor

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def cursor(self) -> Cursor:
            return self.value

    cursor = Cursor()
    monkeypatch.setattr(sample_artwork, "open_connection", lambda: Connection(cursor))
    digest = sample_artwork.save_sample_artwork("manga", b"art", "prompt")
    assert len(digest) == 64
    assert "ON CONFLICT" in cursor.calls[0][0]
    cursor.row = (b"art",)
    assert sample_artwork.load_sample_artwork(digest) == b"art"
    cursor.row = (b"changed",)
    with pytest.raises(ValueError, match="integrity"):
        sample_artwork.load_sample_artwork(digest)
    cursor.row = None
    with pytest.raises(ValueError, match="not available"):
        sample_artwork.load_sample_artwork(digest)
    with pytest.raises(ValueError):
        sample_artwork.load_sample_artwork("not hex")


def _paper_source() -> str:
    blocks = [
        "JOURNAL OF TESTS",
        "Synthetic effect",
        "Test Author",
        "Testing Lab",
        "Fictional study",
        "INTRODUCTION\nShort body.",
        "METHODS\nShort body.",
        "RESULTS\nShort body.",
        "INPUT\nSIMULATE\nANALYZE",
        "DISCUSSION\nShort body.",
        "Figure 1.",
        "Y axis\n0\n25\n50\n75\n100\nA\nB\nC\nD\nTime\nControl\nTreatment",
        "LIMITATIONS\nShort body.",
        "References\nNone.",
        "Synthetic sample.",
    ]
    return "\n\n".join(blocks)


@pytest.mark.parametrize("bars", [False, True])
def test_render_scientific_paper_draws_line_and_bar_charts(bars: bool) -> None:
    with pymupdf.open() as document:
        page = document.new_page(width=595, height=842)
        render_scientific_paper(page, _paper_source(), bars=bars)
        assert page.get_drawings()
    with pymupdf.open() as document:
        page = document.new_page()
        with pytest.raises(ValueError, match="fifteen"):
            render_scientific_paper(page, "too short", bars=bars)


def test_scientific_diagram_validation_and_text_overflow(monkeypatch: pytest.MonkeyPatch) -> None:
    with pymupdf.open() as document:
        page = document.new_page()
        with pytest.raises(ValueError, match="three labels"):
            _flow(page, ["one", "two"], (0, 0, 0))
        with pytest.raises(ValueError, match="does not fit"):
            _box(page, pymupdf.Rect(0, 0, 1, 1), "too large", 20, "helv", (0, 0, 0))


def test_sample_builder_covers_styles_and_persists_before_return(tmp_path) -> None:
    styles: tuple[SampleStyle, ...] = (
        "text",
        "scanned",
        "scientific",
        "scientific-line",
        "scientific-bar",
        "vertical",
    )
    for style in styles:
        source = (
            _paper_source()
            if style in {"scientific-line", "scientific-bar"}
            else "Synthetic effect\nAbstract\nSome short body."
            if style == "scientific"
            else "Hello world"
        )
        case = make_case(tmp_path / style, style=style, source=source)
        saved: list[bytes] = []
        result = build_sample_pdf(case, saved.append)
        assert saved == [result]
        with pymupdf.open(stream=result, filetype="pdf") as document:
            assert document.page_count == 1
            if style == "scanned":
                assert document[0].get_text() == ""


def test_comics_cover_panels_artwork_and_fit_failures(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    manga = make_case(
        tmp_path / "manga", style="manga", source="準備はいい？\nうん！\n急ごう。\n忘れないで。"
    )
    manhwa = make_case(
        tmp_path / "manhwa", style="manhwa", source="One two\nThree four\nFive six\nSeven eight"
    )
    for case in (manga, manhwa):
        result = build_sample_pdf(case, lambda content: None)
        with pymupdf.open(stream=result, filetype="pdf") as document:
            assert document.page_count == 1

    buffer = BytesIO()
    Image.new("RGB", (400, 1600), (220, 220, 220)).save(buffer, format="PNG")
    artwork = buffer.getvalue()
    monkeypatch.setattr(samples, "load_sample_artwork", lambda digest: artwork)
    illustrated_manga = make_case(
        tmp_path / "illustrated-manga",
        style="manga",
        source="長い長い長い台詞\n短い\n三番目\n四番目",
        artwork_sha256="a" * 64,
    )
    illustrated_manhwa = make_case(
        tmp_path / "illustrated-manhwa",
        style="manhwa",
        source="Dialogue one\nDialogue two\nDialogue three\nDialogue four",
        artwork_sha256="b" * 64,
    )
    for case in (illustrated_manga, illustrated_manhwa):
        result = build_sample_pdf(case, lambda content: None)
        with pymupdf.open(stream=result, filetype="pdf") as document:
            assert document.page_count == 1

    with pymupdf.open() as document:
        page = document.new_page()
        with pytest.raises(ValueError, match="four speech bubbles"):
            _comic(page, ["one"], True, None)
        with pytest.raises(ValueError, match="does not fit"):
            _textbox(page, pymupdf.Rect(0, 0, 1, 1), "too much text", "helv", 30)

    monkeypatch.setattr(pymupdf.Page, "insert_textbox", lambda *args, **kwargs: -1)
    with pymupdf.open() as document:
        page = document.new_page()
        with pytest.raises(ValueError, match="speech bubble"):
            _illustrated_comic(page, ["a", "b", "c", "d"], False, artwork)


def test_artwork_size_and_vertical_punctuation_branches() -> None:
    with pymupdf.open() as document:
        page = document.new_page()
        _vertical(page, "漢字、。", 200, 90, 20, 22, max_rows=1)
        assert page.get_text()
