from translate_pdf.text2pdf.utils import lettering_style


class FakeDocument:
    def __init__(self) -> None:
        self.streams = {
            1: b"BT /F1 10 Tf 1 0 0 1 2 3 Tm (text) Tj ET 0 Tr",
            2: b"BT /F1 10 Tf (not a form) Tj ET",
        }
        self.updates: dict[int, bytes] = {}

    def xref_length(self) -> int:
        return 3

    def xref_get_key(self, xref: int, key: str) -> tuple[str, str]:
        return ("name", "/Form") if xref == 1 else ("name", "/Image")

    def xref_stream(self, xref: int) -> bytes:
        return self.streams[xref]

    def update_stream(self, xref: int, stream: bytes) -> None:
        self.updates[xref] = stream


def test_emphasis_returns_early_when_no_style_is_requested() -> None:
    document = FakeDocument()

    lettering_style.apply_lettering_emphasis(
        document,
        1,
        bold=False,
        italic=False,
        font_size=12,
        color=(0, 0, 0),
    )

    assert not document.updates


def test_emphasis_shears_italic_and_strokes_bold_text() -> None:
    document = FakeDocument()

    lettering_style.apply_lettering_emphasis(
        document,
        1,
        bold=True,
        italic=True,
        font_size=12,
        color=(1, 0.5, 0),
    )

    stream = document.updates[1]
    assert b"1 0 0.2 1 2 3 Tm" in stream
    assert b"BT 2 Tr" in stream
    assert b"2 Tr" in stream
    assert b"1 0.5 0 RG 0.24 w" in stream
    assert 2 not in document.updates


def test_emphasis_handles_single_style_modes_and_empty_forms() -> None:
    bold = FakeDocument()
    lettering_style.apply_lettering_emphasis(
        bold,
        1,
        bold=True,
        italic=False,
        font_size=4,
        color=(0, 0, 0),
    )
    assert b"0.1 w" in bold.updates[1]

    italic = FakeDocument()
    lettering_style.apply_lettering_emphasis(
        italic,
        1,
        bold=False,
        italic=True,
        font_size=12,
        color=(0, 0, 0),
    )
    assert b"1 0 0.2 1 2 3 Tm" in italic.updates[1]

    empty = FakeDocument()
    empty.streams[1] = b"q 1 0 0 1 0 0 cm Q"
    lettering_style.apply_lettering_emphasis(
        empty,
        1,
        bold=True,
        italic=True,
        font_size=12,
        color=(0, 0, 0),
    )
    assert not empty.updates
