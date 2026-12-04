from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest

from translate_pdf.ocr2pdf.model.metadata import (
    BoundingBox,
    Ocr2PdfMetadata,
    PageMetadata,
    TextMetadata,
)
from translate_pdf.shared.document.model.document_type import DocumentType
from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.shared.litellm.utils.token_usage import empty_token_usage
from translate_pdf.text2pdf.model.font_asset import FontAsset
from translate_pdf.text2pdf.model.line_span import LineSpan
from translate_pdf.text2pdf.model.pillow_font_metrics import PillowFontMetrics
from translate_pdf.text2pdf.model.resolved_font import ResolvedFont
from translate_pdf.text2pdf.model.text2pdf_config import Text2PdfConfig
from translate_pdf.text2pdf.model.text_line import TextLine
from translate_pdf.text2pdf.model.vertical_bounds import VerticalBounds
from translate_pdf.text2pdf.utils import render_pdf
from translate_pdf.translate.model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
    TranslationMetadata,
)
from translate_pdf.translate.model.translation_provider_config import (
    TranslationProviderConfig,
)


class FakeMetrics:
    def __init__(self, *, supported: bool = True, width: float = 5) -> None:
        self.supported = supported
        self.width = width

    def has_glyph(self, codepoint: int) -> bool:
        return self.supported

    def text_length(self, text: str, *, fontsize: float) -> float:
        return len(text) * self.width * fontsize / 10


class FakePillowMetrics:
    def getlength(self, text: str) -> float:
        return len(text) * 3

    def getmetrics(self) -> tuple[int, int]:
        return 30, 0


def _resolved_font(
    name: str = "mock",
    *,
    supported: bool = True,
    width: float = 5,
    pillow: PillowFontMetrics | None = None,
) -> ResolvedFont:
    return ResolvedFont(
        name,
        FakeMetrics(supported=supported, width=width),
        pillow,
    )


def _metadata(
    text: str,
    x: float = 10,
    y: float = 10,
    width: float = 20,
    height: float = 10,
    family: str | None = "Arial",
    size: str = "10px",
) -> TextMetadata:
    return TextMetadata(text, family, size, BoundingBox(x, y, width, height))


def _translated(source: str, translated: str, x: float = 10, y: float = 10) -> TranslatedTextMetadata:
    return TranslatedTextMetadata(
        TextTranslationMetadata(source, translated), None, "10px", BoundingBox(x, y, 20, 10)
    )


def _text_line(
    source: str = "a",
    translated: str = "b",
    box: BoundingBox | None = None,
    family: str | None = None,
    size: float = 10,
) -> TextLine:
    if box is None:
        box = BoundingBox(10, 10, 20, 10)
    return TextLine(source, translated, box, family, size, box.x + box.width / 2, box.y + box.height / 2)


def _document_page() -> tuple[pymupdf.Document, pymupdf.Page]:
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    return document, page


def test_render_pdf_text_geometry_helpers() -> None:
    assets = {
        "noto sans": SimpleNamespace(family="Noto Sans"),
        "arial": SimpleNamespace(family="Arial"),
    }
    assert render_pdf._default_asset_family(assets) == "Noto Sans"
    assert render_pdf._default_asset_family({"other": assets["arial"]}) == "Arial"
    assert render_pdf._default_asset_family({}) == ""
    assert render_pdf._required_codepoints("A\tB\né") == {32, 65, 66, 233}
    assert render_pdf._supports_text(_resolved_font(), "abc")
    assert not render_pdf._supports_text(_resolved_font("helv"), "漢")
    assert render_pdf._supports_text(_resolved_font("mock"), "漢")
    assert render_pdf._union_bounding_boxes([BoundingBox(1, 2, 3, 4), BoundingBox(0, 4, 8, 2)]) == BoundingBox(0, 2, 8, 4)


def test_build_text_lines_groups_spans_and_checks_alignment() -> None:
    ocr = PageMetadata(
        2,
        [
            _metadata("Good", x=0, y=10, width=20, family="Arial"),
            _metadata(" morning", x=24, y=11, width=35, family="Arial"),
            _metadata("single", x=0, y=60, width=25),
            _metadata("  ", x=0, y=80),
            _metadata("missing", x=0, y=90),
        ],
    )
    translated = TranslatedPageMetadata(
        2,
        [
            _translated("Good", "Bonjour", 0, 10),
            _translated(" morning", " matin", 24, 11),
            _translated("single", "one", 0, 60),
            _translated("  ", "ignored", 0, 80),
            _translated("missing", " ", 0, 90),
        ],
    )
    lines = render_pdf._build_text_lines(ocr, translated)
    assert len(lines) == 2
    assert lines[0].source_text == "Good morning"
    assert lines[0].translated_text == "Bonjour matin"
    assert lines[0].font_family == "Arial"
    assert lines[1].translated_text == "one"
    mismatched_page = TranslatedPageMetadata(2, [_translated("wrong", "x")] * 5)
    with pytest.raises(ValueError, match="differs"):
        render_pdf._build_text_lines(ocr, mismatched_page)

    first = LineSpan(_metadata("A", x=0, y=0, width=10, height=10), _translated("A", "1"))
    near = LineSpan(_metadata("B", x=12, y=1, width=10, height=10), _translated("B", "2"))
    far = LineSpan(_metadata("C", x=80, y=0, width=10, height=10), _translated("C", "3"))
    low = LineSpan(_metadata("D", x=12, y=20, width=10, height=10), _translated("D", "4"))
    assert render_pdf._same_visual_line([first], near)
    assert not render_pdf._same_visual_line([first], far)
    assert not render_pdf._same_visual_line([first], low)


def test_join_line_spans_spacing_and_font_family_votes() -> None:
    group = [
        LineSpan(_metadata("A", x=0, width=10, family="Serif"), _translated("A", "1")),
        LineSpan(_metadata("B", x=11, width=10, family="Serif"), _translated("B", "2")),
        LineSpan(_metadata(" C", x=50, width=10, family=None), _translated(" C", "3")),
    ]
    assert render_pdf._join_line_span_text(group, translated=False) == "AB C"
    assert render_pdf._join_line_span_text(group, translated=True) == "12 3"
    combined = render_pdf._combine_line(group)
    assert combined.font_family == "Serif"
    assert combined.source_text == "AB C"
    no_family = render_pdf._combine_line(
        [LineSpan(_metadata("X", family=None), _translated("X", "x"))]
    )
    assert no_family.font_family is None
    adjacent = [
        LineSpan(_metadata("a", x=0, width=1), _translated("a", "x")),
        LineSpan(_metadata("b", x=100, width=1), _translated("b", "y")),
    ]
    assert render_pdf._join_line_span_text(adjacent, translated=False) == "ab"
    with_space = [
        LineSpan(_metadata("a ", x=0, width=2), _translated("a ", "x")),
        LineSpan(_metadata("b", x=2, width=2), _translated("b", "y")),
    ]
    assert render_pdf._join_line_span_text(with_space, translated=True) == "x y"

    previous = LineSpan(_metadata("hello", x=0, width=20), _translated("hello", "hola"))
    separated = LineSpan(_metadata("world", x=24, width=20), _translated("world", "mundo"))
    touching = LineSpan(_metadata("world", x=21, width=20), _translated("world", "mundo"))
    assert render_pdf._needs_span_separator(previous, separated, "hello", "world")
    assert not render_pdf._needs_span_separator(previous, touching, "hello", "world")
    assert not render_pdf._needs_span_separator(previous, separated, "", "world")


def test_vertical_bounds_and_horizontal_collision_regions() -> None:
    page_rect = pymupdf.Rect(0, 0, 100, 100)
    overlapping = [_text_line("a", box=BoundingBox(10, 10, 20, 20)), _text_line("b", box=BoundingBox(15, 25, 20, 20))]
    bounds = render_pdf._resolve_vertical_bounds(overlapping, page_rect, 12)
    assert bounds[0].bottom <= bounds[1].top
    separated = [_text_line("a", box=BoundingBox(0, 0, 10, 10)), _text_line("b", box=BoundingBox(50, 50, 10, 10))]
    separated_bounds = render_pdf._resolve_vertical_bounds(separated, page_rect, 2)
    assert len(separated_bounds) == 2
    same_row = [_text_line("a", box=BoundingBox(0, 10, 10, 10)), _text_line("b", box=BoundingBox(5, 10, 10, 10))]
    render_pdf._resolve_vertical_bounds(same_row, page_rect, 20)
    vertical = VerticalBounds(0, 100)
    left, right = render_pdf._horizontal_bounds(
        page_rect,
        _text_line(box=BoundingBox(40, 20, 20, 10)),
        vertical,
        [
            _text_line(box=BoundingBox(0, 20, 10, 10)),
            _text_line(box=BoundingBox(80, 20, 10, 10)),
            _text_line(box=BoundingBox(50, 20, 10, 10)),
        ],
        [vertical, vertical, VerticalBounds(200, 300)],
        2,
    )
    assert left >= 12
    assert right <= 78


def test_prepare_line_respects_vertical_horizontal_and_width_limits() -> None:
    document, page = _document_page()
    line = _text_line("source", "translated", BoundingBox(50, 30, 20, 15))
    font = _resolved_font(width=10)
    config = Text2PdfConfig(box_padding_rem=0.2)
    assert render_pdf._prepare_line(
        page, line, VerticalBounds(20, 50), [line], [VerticalBounds(20, 50)], font, config, 2, 1
    ) is not None
    pillow_metrics = SimpleNamespace(
        getmetrics=lambda: (800, 200), getlength=lambda text: len(text) * 5
    )
    assert render_pdf._prepare_line(
        page,
        line,
        VerticalBounds(20, 50),
        [line],
        [VerticalBounds(20, 50)],
        _resolved_font(pillow=pillow_metrics),
        config,
        2,
        1,
    ) is not None
    zero_height_metrics = SimpleNamespace(
        getmetrics=lambda: (0, 0), getlength=lambda text: len(text) * 5
    )
    assert render_pdf._prepare_line(
        page,
        line,
        VerticalBounds(20, 50),
        [line],
        [VerticalBounds(20, 50)],
        _resolved_font(pillow=zero_height_metrics),
        config,
        2,
        1,
    ) is not None
    assert render_pdf._prepare_line(
        page, line, VerticalBounds(5, 5), [line], [VerticalBounds(5, 5)], font, config, 2, 1
    ) is None
    tight = render_pdf._prepare_line(
        page,
        line,
        VerticalBounds(20, 50),
        [line, _text_line("other", box=BoundingBox(71, 20, 20, 30))],
        [VerticalBounds(20, 50), VerticalBounds(20, 50)],
        font,
        Text2PdfConfig(box_padding_rem=0),
        0,
        1,
    )
    assert tight is not None
    assert tight.box.x1 <= 71
    zero_source_width = _text_line("", "", BoundingBox(30, 30, 0, 5))
    assert render_pdf._prepare_line(
        page,
        zero_source_width,
        VerticalBounds(25, 45),
        [zero_source_width],
        [VerticalBounds(25, 45)],
        _resolved_font(width=0),
        Text2PdfConfig(),
        0,
        1,
    ) is not None
    document.close()


def test_font_coverage_uses_assets_or_builtin_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    document, page = _document_page()
    original = _resolved_font("japan", supported=False)
    assert render_pdf._ensure_font_coverage(page, _resolved_font(), "abc", 0, {}, {}) .resource_name == "mock"

    asset = FontAsset("fallback", "Regular", Path("fallback.ttf"), metrics=object())
    replacement = _resolved_font("TPDF0", supported=True)
    monkeypatch.setattr(asset.__class__, "pdf_font", property(lambda self: FakeMetrics()))
    monkeypatch.setattr(render_pdf, "_insert_font_file", lambda *args: replacement)
    cache: dict[str, ResolvedFont] = {}
    assert render_pdf._ensure_font_coverage(page, original, "abc", 0, {"fallback": asset}, cache) is replacement
    assert cache["fallback"] is replacement
    assert render_pdf._ensure_font_coverage(
        page, original, "abc", 0, {"fallback": asset}, cache
    ) is replacement

    broken_asset = FontAsset("broken", "Regular", Path("broken.ttf"), metrics=object())
    monkeypatch.setattr(broken_asset.__class__, "pdf_font", property(lambda self: FakeMetrics(supported=False)))
    monkeypatch.setattr(render_pdf.pymupdf, "Font", lambda *, fontname: _resolved_font(fontname).metrics)
    japan = render_pdf._ensure_font_coverage(page, original, "abc", 1, {"broken": broken_asset}, {})
    assert japan.resource_name == "japan"
    japan_cache = {"japan": _resolved_font("japan")}
    assert render_pdf._ensure_font_coverage(
        page, original, "abc", 1, {"broken": broken_asset}, japan_cache
    ) is japan_cache["japan"]
    monkeypatch.setattr(render_pdf.pymupdf, "Font", lambda *, fontname: _resolved_font(fontname, supported=False).metrics)
    with pytest.raises(ValueError, match="No available font"):
        render_pdf._ensure_font_coverage(page, original, "abc", 2, {}, {})
    document.close()


def test_font_name_resolution_and_measurement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    document, page = _document_page()
    assert render_pdf._builtin_font_name("Droid Sans Fallback") == "japan"
    assert render_pdf._builtin_font_name("Arial") == "helv"
    assert render_pdf._builtin_font_name("Times New Roman") == "tiro"
    assert render_pdf._builtin_font_name("Courier New") == "cour"
    assert render_pdf._builtin_font_name("Symbol") == "symb"
    assert render_pdf._builtin_font_name("Zapf Dingbats") == "zadb"
    assert render_pdf._builtin_font_name("unknown") is None
    assert render_pdf._normalized_font_name("ABC+NotoSansJP-Bold") == "notosansjp"
    assert render_pdf._read_font_size("12 pt") == 12
    assert render_pdf._read_font_size("invalid") == render_pdf.DEFAULT_FONT_SIZE
    assert render_pdf._read_font_size("-1") == render_pdf.DEFAULT_FONT_SIZE
    assert render_pdf._read_font_size("inf") == render_pdf.DEFAULT_FONT_SIZE
    assert render_pdf._rgb("#804020") == (128 / 255, 64 / 255, 32 / 255)

    assert render_pdf._resolve_font(document, page, "helv", 1, {}).resource_name == "helv"
    font_path = Path("fonts/Roboto/Roboto-Variable.ttf").resolve()
    configured = render_pdf._resolve_font(document, page, str(font_path), 4, {})
    assert configured.resource_name.startswith("TPDF4")
    pillow_metrics = render_pdf.ImageFont.truetype(font_path.as_posix(), size=1000)
    pdf_metrics = render_pdf.pymupdf.Font(fontfile=font_path.as_posix())
    inserted = render_pdf._insert_font_file(
        page, font_path, 8, pillow_metrics=pillow_metrics, pdf_metrics=pdf_metrics
    )
    assert inserted.resource_name == "TPDF8"
    assert render_pdf._available_font_resource_name(page, 4) == "TPDF4_"
    assert render_pdf._find_embedded_font(document, page, "absent") is None
    assert render_pdf._text_width(_resolved_font(width=8), "ab\nabc", 10) == 24
    assert render_pdf._text_width(
        _resolved_font(pillow=FakePillowMetrics()),
        "abc",
        10,
    ) == 0.09
    document.close()


def test_insert_text_retries_smaller_sizes_and_fails() -> None:
    class FakePage:
        def __init__(self, outcomes: list[float]) -> None:
            self.outcomes = outcomes
            self.sizes: list[float] = []

        def insert_textbox(self, box: pymupdf.Rect, text: str, **kwargs: object) -> float:
            self.sizes.append(float(kwargs["fontsize"]))
            return self.outcomes.pop(0)

    font = _resolved_font()
    page = FakePage([-1, 1])
    render_pdf._insert_text(page, pymupdf.Rect(0, 0, 10, 10), "text", font, 10, (0, 0, 0))
    assert page.sizes == [10, 9]
    impossible_page = FakePage([-1] * 10)
    impossible_box = pymupdf.Rect(0, 0, 1, 1)
    with pytest.raises(ValueError, match="cannot fit"):
        render_pdf._insert_text(impossible_page, impossible_box, "x", font, 0.1, (0, 0, 0))


def test_embedded_font_lookup_and_resolver_fallbacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FontPage:
        def __init__(self, fonts: list[tuple[object, ...]]) -> None:
            self.fonts = fonts

        def get_fonts(self, *, full: bool) -> list[tuple[object, ...]]:
            return self.fonts

    class FontDocument:
        def __init__(self, result: tuple[object, ...]) -> None:
            self.result = result
            self.extracted: list[int] = []

        def extract_font(self, xref: int) -> tuple[object, ...]:
            self.extracted.append(xref)
            return self.result

    embedded = FontDocument(("base", "ttf", "Type1", b"font"))
    assert render_pdf._find_embedded_font(embedded, FontPage([]), "") is None
    for info in (
        (1, "a"),
        (0, "x", "", "ABC+Other"),
        (0, "x", "", "ABC+NotoSans"),
        (1, "x", "", "ABC+NotoSans"),
    ):
        assert render_pdf._find_embedded_font(embedded, FontPage([info]), "Noto Sans") is None
    assert render_pdf._find_embedded_font(
        embedded, FontPage([(2, "x", "", "ABC+NotoSans-Bold", "F1")]), "Noto Sans"
    ) == b"font"
    for extraction in (
        ("base", "ttf", "Type1"),
        ("base", "ttf", "Type1", "not bytes"),
        ("base", "ttf", "Type1", b""),
    ):
        assert render_pdf._find_embedded_font(
            FontDocument(extraction),
            FontPage([(2, "x", "", "ABC+NotoSans", "F1")]),
            "Noto Sans",
        ) is None

    document, page = _document_page()
    font_path = Path("fonts/Roboto/Roboto-Variable.ttf").resolve()
    font_bytes = font_path.read_bytes()
    monkeypatch.setattr(render_pdf, "_find_embedded_font", lambda doc, current_page, family: font_bytes)
    monkeypatch.setattr(render_pdf.ImageFont, "truetype", lambda source, size: (_ for _ in ()).throw(OSError("metrics unavailable")))
    embedded_font = render_pdf._resolve_font(document, page, "Embedded", 7, {})
    assert embedded_font.resource_name.startswith("TPDF7")
    assert embedded_font.pillow_metrics is None

    replacement = _resolved_font("replacement")
    asset = FontAsset("chosen", "regular", font_path, metrics=object())
    monkeypatch.setattr(render_pdf, "_find_embedded_font", lambda doc, current_page, family: None)
    monkeypatch.setattr(render_pdf, "_insert_font_file", lambda *args: replacement)
    assert render_pdf._resolve_font(document, page, "chosen", 0, {"chosen": asset}) is replacement
    assert render_pdf._resolve_font(
        document, page, "unknown", 0, {"noto sans jp": asset}
    ) is replacement

    def fail_font_file(*args: object) -> ResolvedFont:
        raise OSError("invalid font")

    monkeypatch.setattr(render_pdf, "_insert_font_file", fail_font_file)
    assert render_pdf._resolve_font(document, page, "unknown", 0, {}) .resource_name == "japan"
    original_font = render_pdf.pymupdf.Font

    def no_japan(*, fontname: str) -> pymupdf.Font:
        if fontname == "japan":
            raise RuntimeError("fallback missing")
        return original_font(fontname=fontname)

    monkeypatch.setattr(render_pdf.pymupdf, "Font", no_japan)
    assert render_pdf._resolve_font(document, page, "unknown", 0, {}).resource_name == "helv"

    def no_helvetica(*, fontname: str) -> pymupdf.Font:
        if fontname == "helv":
            raise RuntimeError("built-in font unavailable")
        return original_font(fontname=fontname)

    monkeypatch.setattr(render_pdf.pymupdf, "Font", no_helvetica)
    assert render_pdf._resolve_font(document, page, "Arial", 0, {}).resource_name == "japan"
    document.close()


def test_render_page_renders_lines_and_noop_for_blank_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document, page = _document_page()
    blank_ocr = PageMetadata(1, [])
    blank_translated = TranslatedPageMetadata(1, [])
    config = Text2PdfConfig(font_family="helv", background_opacity=0)
    assert render_pdf._render_page(
        document,
        page,
        blank_ocr,
        blank_translated,
        config,
        (),
        {},
        LlmConfig(model="test/model"),
    ) == {"lines": [], "recommendations": {}}

    ocr = PageMetadata(1, [_metadata("hello", x=20, y=20, width=40, height=15, family="helv")])
    translated = TranslatedPageMetadata(1, [_translated("hello", "bonjour", 20, 20)])
    plan = render_pdf._render_page(
        document,
        page,
        ocr,
        translated,
        config,
        (),
        {},
        LlmConfig(model="test/model"),
    )
    assert len(plan["lines"]) == 1

    asset = FontAsset("Serif", "Regular", Path("fonts/Roboto/Roboto-Variable.ttf"), metrics=object())
    monkeypatch.setattr(
        render_pdf,
        "evaluate_page_fonts",
        lambda *args, **kwargs: {0: render_pdf.FontRecommendation("Serif", 0.8)},
    )
    monkeypatch.setattr(render_pdf, "_resolve_font", lambda *args: _resolved_font("chosen"))
    monkeypatch.setattr(render_pdf, "_insert_text", lambda *args: None)
    recommendation_plan = render_pdf._render_page(
        document,
        page,
        ocr,
        translated,
        Text2PdfConfig(),
        (asset,),
        {"serif": asset},
        LlmConfig(model="test/model"),
    )
    assert recommendation_plan["recommendations"]["0"]["family"] == "Serif"
    document.close()


def _ocr_run(page: PageMetadata, *, success: bool = True) -> Ocr2PdfMetadata:
    return Ocr2PdfMetadata(
        run_id=1,
        document_id=2,
        ocr_provider="mock",
        duration_seconds=0,
        success=success,
        needed_ocr=False,
        status="OK",
        error_list=[],
        artifacts=[],
        token_usage=empty_token_usage(),
        data=[page],
    )


def _translation_run(page: TranslatedPageMetadata, *, success: bool = True) -> TranslationMetadata:
    return TranslationMetadata(
        model="mock",
        source_language="en",
        target_language="fr",
        duration_seconds=0,
        success=success,
        status="OK",
        error_list=[],
        artifacts=[],
        token_usage=empty_token_usage(),
        cached_pages=0,
        translated_pages=1,
        data=[page],
    )


def test_render_translated_pdf_routes_pages_and_reports_plans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_pdf = tmp_path / "source.pdf"
    document = pymupdf.open()
    document.new_page(width=200, height=100)
    document.save(source_pdf)
    document.close()
    output_pdf = tmp_path / "nested" / "result.pdf"
    unchanged = PageMetadata(1, [_metadata("same")])
    translated_same = TranslatedPageMetadata(1, [_translated("same", "same")])
    plans: list[tuple[int, dict[str, object]]] = []
    result = render_pdf.render_translated_pdf(
        source_pdf,
        output_pdf,
        _ocr_run(unchanged),
        _translation_run(translated_same),
        Text2PdfConfig(),
        on_page_plan=lambda number, plan: plans.append((number, plan)),
    )
    assert result.page_count == 1
    assert plans[0][1]["mode"] == "unchanged"
    assert output_pdf.is_file()

    changed = PageMetadata(1, [_metadata("hello")])
    changed_translation = TranslatedPageMetadata(1, [_translated("hello", "bonjour")])
    monkeypatch.setattr(render_pdf, "load_font_assets", lambda directory: ())
    monkeypatch.setattr(render_pdf, "render_visual_page", lambda *args, **kwargs: {"mode": "visual"})
    visual_plans: list[dict[str, object]] = []
    render_pdf.render_translated_pdf(
        source_pdf,
        output_pdf,
        _ocr_run(changed),
        _translation_run(changed_translation),
        Text2PdfConfig(),
        layout_config=LlmConfig(model="layout/model"),
        on_page_plan=lambda number, plan: visual_plans.append(plan),
    )
    assert visual_plans[0]["mode"] == "visual"
    assert visual_plans[0]["document_type"] == DocumentType.MANGA.value

    monkeypatch.setattr(
        DocumentType,
        "uses_visual_layout",
        property(lambda document_type: False),
    )
    monkeypatch.setattr(render_pdf, "_render_page", lambda *args: {"mode": "text"})
    text_plans: list[dict[str, object]] = []
    render_pdf.render_translated_pdf(
        source_pdf,
        output_pdf,
        _ocr_run(changed),
        _translation_run(changed_translation),
        Text2PdfConfig(),
        translation_config=TranslationProviderConfig(model="translate/model"),
        document_type=DocumentType.MANGA,
        on_page_plan=lambda number, plan: text_plans.append(plan),
    )
    assert text_plans[0]["mode"] == "text"


def test_render_translated_pdf_validates_pages_and_cleans_failed_exports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_pdf = tmp_path / "source.pdf"
    document = pymupdf.open()
    document.new_page()
    document.save(source_pdf)
    document.close()
    output_pdf = tmp_path / "result.pdf"
    page = PageMetadata(1, [_metadata("hello")])
    translated = TranslatedPageMetadata(1, [_translated("hello", "salut")])
    config = Text2PdfConfig()
    successful_ocr = _ocr_run(page)
    successful_translation = _translation_run(translated)
    failed_ocr = _ocr_run(page, success=False)
    failed_translation = _translation_run(translated, success=False)
    with pytest.raises(ValueError, match="OCR step"):
        render_pdf.render_translated_pdf(source_pdf, output_pdf, failed_ocr, successful_translation, config)
    with pytest.raises(ValueError, match="Translation step"):
        render_pdf.render_translated_pdf(source_pdf, output_pdf, successful_ocr, failed_translation, config)
    mismatched_page_translation_run = _translation_run(TranslatedPageMetadata(2, []))
    with pytest.raises(ValueError, match="page sets"):
        render_pdf.render_translated_pdf(source_pdf, output_pdf, successful_ocr, mismatched_page_translation_run, config)
    page_two = PageMetadata(2, [_metadata("hello")])
    translation_two = TranslatedPageMetadata(2, [_translated("hello", "salut")])
    outside_page_ocr_run = _ocr_run(page_two)
    outside_page_translation_run = _translation_run(translation_two)
    with pytest.raises(Exception, match="Page number is outside"):
        render_pdf.render_translated_pdf(source_pdf, output_pdf, outside_page_ocr_run, outside_page_translation_run, config)
    empty_page_translation_run = _translation_run(TranslatedPageMetadata(1, []))
    with pytest.raises(Exception, match="span counts"):
        render_pdf.render_translated_pdf(source_pdf, output_pdf, successful_ocr, empty_page_translation_run, config)
    wrong_source_translation_run = _translation_run(
        TranslatedPageMetadata(1, [_translated("wrong", "x")])
    )
    with pytest.raises(Exception, match="source text differs"):
        render_pdf.render_translated_pdf(source_pdf, output_pdf, successful_ocr, wrong_source_translation_run, config)

    monkeypatch.setattr(render_pdf, "load_font_assets", lambda directory: ())
    monkeypatch.setattr(render_pdf, "render_visual_page", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("render failed")))
    render_failure_ocr_run = _ocr_run(page)
    render_failure_translation_run = _translation_run(translated)
    with pytest.raises(Exception, match="Unexpected failure"):
        render_pdf.render_translated_pdf(source_pdf, output_pdf, render_failure_ocr_run, render_failure_translation_run, config)
    assert not output_pdf.exists()

    monkeypatch.setattr(render_pdf, "render_visual_page", lambda *args, **kwargs: {"mode": "visual"})

    def callback_error(page_number: int, plan: dict[str, object]) -> None:
        raise RuntimeError("callback failed")

    callback_ocr_run = _ocr_run(page)
    callback_translation_run = _translation_run(translated)
    with pytest.raises(Exception, match="persist page plan"):
        render_pdf.render_translated_pdf(source_pdf, output_pdf, callback_ocr_run, callback_translation_run, config, on_page_plan=callback_error)


def test_render_translated_pdf_handles_optional_callbacks_and_font_asset_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_pdf = tmp_path / "source.pdf"
    document = pymupdf.open()
    document.new_page(width=200, height=100)
    document.new_page(width=200, height=100)
    document.save(source_pdf)
    document.close()
    output_pdf = tmp_path / "result.pdf"
    unchanged_page = PageMetadata(1, [_metadata("same")])
    unchanged_translation = TranslatedPageMetadata(1, [_translated("same", "same")])
    monkeypatch.setattr(
        DocumentType,
        "uses_visual_layout",
        property(lambda document_type: False),
    )
    render_pdf.render_translated_pdf(
        source_pdf,
        output_pdf,
        _ocr_run(unchanged_page),
        _translation_run(unchanged_translation),
        Text2PdfConfig(),
    )

    changed_pages = [
        PageMetadata(number, [_metadata("source")]) for number in (1, 2)
    ]
    translated_pages = [
        TranslatedPageMetadata(number, [_translated("source", "translated")])
        for number in (1, 2)
    ]
    ocr_run = _ocr_run(changed_pages[0])
    ocr_run.data.append(changed_pages[1])
    translation_run = _translation_run(translated_pages[0])
    translation_run.data.append(translated_pages[1])
    assets = (
        FontAsset("Arial", "Regular", Path("first.ttf"), metrics=object()),
        FontAsset("arial", "Bold", Path("second.ttf"), metrics=object()),
    )
    load_calls = 0
    seen_assets: list[dict[str, FontAsset]] = []

    def load_assets(directory: Path) -> tuple[FontAsset, ...]:
        nonlocal load_calls
        load_calls += 1
        return assets

    def render_text_page(
        document: pymupdf.Document,
        page: pymupdf.Page,
        ocr_page: PageMetadata,
        translated_page: TranslatedPageMetadata,
        config: Text2PdfConfig,
        font_assets: tuple[FontAsset, ...],
        font_assets_by_family: dict[str, FontAsset],
        font_llm_config: LlmConfig,
    ) -> dict[str, object]:
        seen_assets.append(font_assets_by_family)
        return {"mode": "text"}

    monkeypatch.setattr(render_pdf, "load_font_assets", load_assets)
    monkeypatch.setattr(render_pdf, "_render_page", render_text_page)

    render_pdf.render_translated_pdf(
        source_pdf,
        output_pdf,
        ocr_run,
        translation_run,
        Text2PdfConfig(font_family="Arial"),
        document_type=DocumentType.MANGA,
    )
    assert load_calls == 1
    assert len(seen_assets) == 2
    assert seen_assets[0]["arial"] is assets[0]
    assert seen_assets[1] is seen_assets[0]

    monkeypatch.setattr(render_pdf, "render_visual_page", lambda *args, **kwargs: {"mode": "visual"})
    render_pdf.render_translated_pdf(
        source_pdf,
        output_pdf,
        _ocr_run(changed_pages[0]),
        _translation_run(translated_pages[0]),
        Text2PdfConfig(font_family="Arial"),
    )


def test_render_translated_pdf_preserves_existing_error_and_logs_cleanup_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    source_pdf = tmp_path / "source.pdf"
    document = pymupdf.open()
    document.new_page()
    document.save(source_pdf)
    document.close()
    output_pdf = tmp_path / "result.pdf"
    page = PageMetadata(1, [_metadata("source")])
    translated = TranslatedPageMetadata(1, [_translated("source", "translated")])
    failure = RuntimeError("same failure")

    def callback(page_number: int, plan: dict[str, object]) -> None:
        raise failure

    monkeypatch.setattr(render_pdf, "describe_text2pdf_error", lambda error, **kwargs: error)
    monkeypatch.setattr(render_pdf, "render_visual_page", lambda *args, **kwargs: {"mode": "visual"})
    original_unlink = Path.unlink

    def fail_export_cleanup(path: Path, *, missing_ok: bool = False) -> None:
        if path == output_pdf:
            raise OSError("cleanup failed")
        original_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", fail_export_cleanup)
    ocr_run = _ocr_run(page)
    translation_run = _translation_run(translated)
    config = Text2PdfConfig(font_family="Arial")
    with pytest.raises(RuntimeError, match="same failure") as raised:
        render_pdf.render_translated_pdf(
            source_pdf,
            output_pdf,
            ocr_run,
            translation_run,
            config,
            on_page_plan=callback,
        )
    assert raised.value is failure
    assert "Could not remove incomplete PDF" in caplog.text


def test_renderer_covers_vertical_collision_and_unavailable_line_bounds() -> None:
    page_rect = pymupdf.Rect(0, 0, 100, 100)
    separated = [
        _text_line("upper", box=BoundingBox(10, 0, 20, 10)),
        _text_line("lower", box=BoundingBox(10, 30, 20, 10)),
    ]
    render_pdf._resolve_vertical_bounds(separated, page_rect, 0)

    line = _text_line("line", box=BoundingBox(40, 20, 20, 10))
    overlapping_left = _text_line("left", box=BoundingBox(35, 20, 20, 10))
    left, right = render_pdf._horizontal_bounds(
        page_rect,
        line,
        VerticalBounds(0, 100),
        [line, overlapping_left],
        [VerticalBounds(0, 100), VerticalBounds(0, 100)],
        0,
    )
    assert left > page_rect.x0
    assert right == page_rect.x1
    _, right_from_right_collision = render_pdf._horizontal_bounds(
        page_rect,
        line,
        VerticalBounds(0, 100),
        [line, _text_line("right", box=BoundingBox(55, 20, 20, 10))],
        [VerticalBounds(0, 100), VerticalBounds(0, 100)],
        0,
    )
    assert right_from_right_collision < page_rect.x1

    document, page = _document_page()
    beyond_page = _text_line("outside", box=BoundingBox(200, 20, 10, 10))
    left_neighbor = _text_line("neighbor", box=BoundingBox(195, 20, 10, 10))
    assert render_pdf._prepare_line(
        page,
        beyond_page,
        VerticalBounds(0, 30),
        [beyond_page, left_neighbor],
        [VerticalBounds(0, 30), VerticalBounds(0, 30)],
        _resolved_font(),
        Text2PdfConfig(),
        0,
        1,
    ) is None
    document.close()


def test_render_page_reuses_fonts_and_skips_unpreparable_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document, page = _document_page()
    metadata = PageMetadata(
        1,
        [
            _metadata("first", x=10, y=10, family="helv"),
            _metadata("second", x=10, y=40, family="helv"),
        ],
    )
    translated = TranslatedPageMetadata(
        1,
        [_translated("first", "uno", 10, 10), _translated("second", "dos", 10, 40)],
    )
    calls: list[str] = []
    resolved = _resolved_font("shared")

    def resolve_font(*args: object) -> ResolvedFont:
        calls.append(str(args[2]))
        return resolved

    monkeypatch.setattr(render_pdf, "_resolve_font", resolve_font)
    monkeypatch.setattr(render_pdf, "_insert_text", lambda *args: None)
    render_pdf._render_page(
        document,
        page,
        metadata,
        translated,
        Text2PdfConfig(),
        (),
        {},
        LlmConfig(model="test/model"),
    )
    assert calls == ["helv"]

    monkeypatch.setattr(render_pdf, "_prepare_line", lambda *args: None)
    plan = render_pdf._render_page(
        document,
        page,
        metadata,
        translated,
        Text2PdfConfig(),
        (),
        {},
        LlmConfig(model="test/model"),
    )
    assert plan["lines"] == []
    document.close()


def test_resolver_and_font_coverage_error_fallbacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    document, page = _document_page()
    font_path = tmp_path / "broken.ttf"
    font_path.write_bytes(b"not a font")

    def fail_font_file(*args: object) -> ResolvedFont:
        raise OSError("invalid font")

    monkeypatch.setattr(render_pdf, "_insert_font_file", fail_font_file)
    monkeypatch.setattr(render_pdf, "_find_embedded_font", lambda *args: None)
    assert render_pdf._resolve_font(document, page, str(font_path), 0, {}).resource_name == "japan"
    asset = FontAsset("Chosen", "Regular", font_path, metrics=object())
    assert render_pdf._resolve_font(document, page, "chosen", 0, {"chosen": asset}).resource_name == "japan"
    assert render_pdf._resolve_font(document, page, "", 0, {}).resource_name == "japan"

    fallback_asset = FontAsset("Noto Sans", "Regular", font_path, metrics=object())
    assert render_pdf._resolve_font(
        document, page, "unknown", 0, {"noto sans": fallback_asset}
    ).resource_name == "japan"

    monkeypatch.setattr(render_pdf, "_supports_text", lambda font, text: False)
    covering_asset = FontAsset("Covering", "Regular", font_path, metrics=object())
    monkeypatch.setattr(
        FontAsset,
        "pdf_font",
        property(lambda self: FakeMetrics(supported=True)),
    )
    unsupported_font = _resolved_font(supported=False)
    font_cache: dict[str, ResolvedFont] = {}
    with pytest.raises(ValueError, match="No available font"):
        render_pdf._ensure_font_coverage(
            page,
            unsupported_font,
            "text",
            0,
            {"covering": covering_asset},
            font_cache,
        )

    monkeypatch.setattr(render_pdf, "_find_embedded_font", lambda *args: b"font")
    monkeypatch.setattr(render_pdf, "_available_font_resource_name", lambda *args: "embedded")
    def fail_insert_font(page: pymupdf.Page, **kwargs: object) -> int:
        raise RuntimeError("cannot reuse embedded font")

    monkeypatch.setattr(pymupdf.Page, "insert_font", fail_insert_font)
    assert (
        render_pdf._resolve_font(
            document, page, "Embedded", 0, {}
        ).resource_name
        == "japan"
    )
    document.close()

