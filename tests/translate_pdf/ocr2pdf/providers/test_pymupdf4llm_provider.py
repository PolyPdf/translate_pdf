import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.ocr2pdf.model.ocr_language import OCRLanguage
from translate_pdf.ocr2pdf.providers.pymupdf4llm import (
    py_mu_pdf4llm_provider as provider_module,
)
from translate_pdf.ocr2pdf.providers.pymupdf4llm.py_mu_pdf4llm_provider import (
    PyMuPDF4LLMProvider,
)
from translate_pdf.ocr2pdf.providers.rapidocr.rapidocr_provider import RapidOCRProvider
from translate_pdf.ocr2pdf.providers.rapidtess.rapidtess_provider import (
    RapidTessProvider,
)


def _layout(page_number: int, text: str = "layout") -> str:
    return json.dumps(
        {
            "pages": [
                {
                    "page_number": page_number,
                    "fulltext": [
                        {
                            "lines": [
                                {
                                    "spans": [
                                        {
                                            "text": text,
                                            "font": "Arial",
                                            "size": 10,
                                            "bbox": [1, 2, 20, 12],
                                        }
                                    ]
                                }
                            ]
                        }
                    ],
                    "boxes": [],
                }
            ]
        }
    )


class FakePage:
    number = 2
    parent = object()

    def __init__(self, native_text: str = "native text") -> None:
        self.native_text = native_text

    def get_textpage(self, *, flags: int) -> str:
        return "native-page"

    def get_text(
        self, format: str = "text", *, textpage: str
    ) -> str | dict[str, list[object]]:
        if format == "dict":
            return {"blocks": []}
        return self.native_text

    def get_cdrawings(self) -> list[object]:
        return []

    def get_images(self, *, full: bool) -> list[tuple[int, ...]]:
        return []


class FakeLayoutAPI:
    def __init__(self, raw: str = "", *, invoke_ocr: bool = False) -> None:
        self.raw = raw
        self.invoke_ocr = invoke_ocr
        self.layout_states: list[bool] = []
        self.request: dict[str, object] = {}

    def use_layout(self, yes: bool) -> None:
        self.layout_states.append(yes)

    def to_json(self, doc, **kwargs: object) -> str:
        self.request = kwargs
        if self.invoke_ocr:
            ocr_function = kwargs["ocr_function"]
            ocr_function(FakePage(), 150, "jpn", True)
        return self.raw


def test_layout_success_sets_and_resets_layout_and_tracks_ocr_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = FakeLayoutAPI(_layout(3), invoke_ocr=True)
    provider = PyMuPDF4LLMProvider()
    provider._api = api
    called: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        provider,
        "_run_configured_ocr",
        lambda page, *, dpi, language, keep_ocr_text: called.append(
            (page, dpi, language, keep_ocr_text)
        ),
    )

    result = provider.extract_page(FakePage(), OCRConfig())

    assert provider.name == "pymupdf4llm"
    assert result.page_number == 3
    assert result.text == "layout\n"
    assert result.ocr_attempted
    assert api.layout_states == [True, False]
    assert called[0][1:] == (OCRConfig().ocr_dpi.value, OCRLanguage.JAPANESE, True)
    assert api.request["force_ocr"] is False


def test_layout_failures_fall_back_to_native_text_and_reset_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = FakeLayoutAPI("not-json")
    provider = PyMuPDF4LLMProvider()
    provider._api = api
    result = provider.extract_page(FakePage(), OCRConfig())

    assert result.text == "native text"
    assert result.native_fallback
    assert not result.ocr_attempted
    assert api.layout_states == [True, False]

    empty_api = FakeLayoutAPI(_layout(3, ""))
    provider._api = empty_api
    empty_result = provider.extract_page(FakePage(), OCRConfig())
    assert empty_result.text == "native text"
    assert empty_result.native_fallback

    monkeypatch.setattr(provider, "_get_layout_api", lambda: (_ for _ in ()).throw(ImportError("missing layout")))
    import_failure = provider.extract_page(FakePage(), OCRConfig())
    assert import_failure.native_fallback


def test_forced_ocr_callback_failure_is_reported_as_native_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = FakeLayoutAPI(_layout(3), invoke_ocr=True)
    provider = PyMuPDF4LLMProvider()
    provider._api = api
    monkeypatch.setattr(
        provider,
        "_get_ocr_reason",
        lambda *args: "drawings require OCR",
    )
    monkeypatch.setattr(
        provider,
        "_run_configured_ocr",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("OCR failed")),
    )

    result = provider.extract_page(FakePage(), OCRConfig())

    assert api.request["force_ocr"] is True
    assert result.text == "native text"
    assert result.ocr_attempted
    assert result.native_fallback


def test_configured_ocr_checks_tesseract_and_uses_provider_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = PyMuPDF4LLMProvider()
    page = FakePage()
    monkeypatch.setattr(provider_module.pymupdf, "get_tessdata", lambda: str(tmp_path))
    with pytest.raises(RuntimeError, match="language data is unavailable"):
        provider._run_configured_ocr(
            page,
            dpi=250,
            language=OCRLanguage.JAPANESE,
            keep_ocr_text=True,
        )

    (tmp_path / "jpn.traineddata").touch()
    calls: list[tuple[object, ...]] = []
    adapter = SimpleNamespace(
        exec_ocr=lambda target, **kwargs: calls.append((target, kwargs))
    )
    monkeypatch.setattr(provider_module, "import_module", lambda _: adapter)
    provider._run_configured_ocr(
        page,
        dpi=250,
        language=OCRLanguage.JAPANESE,
        keep_ocr_text=False,
    )
    assert calls[0][1] == {"dpi": 250, "language": "jpn", "keep_ocr_text": False}


def test_rapid_ocr_skips_tesseract_and_provider_names_are_specific(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = RapidOCRProvider()
    assert provider.name == "rapidocr"
    assert provider._requires_tesseract is False
    assert provider._ocr_module_name.endswith("rapidocr_api")
    calls: list[str] = []
    adapter = SimpleNamespace(exec_ocr=lambda page, **kwargs: calls.append("called"))
    monkeypatch.setattr(provider_module, "import_module", lambda _: adapter)
    monkeypatch.setattr(
        provider_module.pymupdf,
        "get_tessdata",
        lambda: pytest.fail("RapidOCR must not use Tesseract data"),
    )
    provider._run_configured_ocr(
        FakePage(), dpi=150, language=OCRLanguage.JAPANESE, keep_ocr_text=True
    )
    assert calls == ["called"]

    tess = RapidTessProvider()
    assert tess.name == "rapidtess"
    assert tess._ocr_module_name.endswith("rapidtess_api")
    assert tess._requires_tesseract


def test_layout_api_is_imported_once_and_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeLayoutAPI()
    imports: list[str] = []
    monkeypatch.setattr(
        provider_module,
        "import_module",
        lambda name: imports.append(name) or api,
    )
    provider = PyMuPDF4LLMProvider()

    assert provider._get_layout_api() is api
    assert provider._get_layout_api() is api
    assert imports == ["pymupdf4llm"]


def test_orphan_page_is_rejected_before_layout_request() -> None:
    page = FakePage()
    page.parent = None
    layout_api = FakeLayoutAPI()
    with pytest.raises(ValueError, match="orphan page"):
        PyMuPDF4LLMProvider._to_layout_json(
            layout_api,
            page,
            OCRLanguage.JAPANESE,
            300,
            lambda *_: None,
            force_ocr=False,
        )
