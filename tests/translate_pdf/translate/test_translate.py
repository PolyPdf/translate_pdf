from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import psycopg2
import pytest

from translate_pdf.ocr2pdf.model.metadata import (
    BoundingBox,
    Ocr2PdfMetadata,
    PageMetadata,
    TextMetadata,
)
from translate_pdf.shared.database.model.translation_page_source import (
    TranslationPageSource,
)
from translate_pdf.shared.litellm.utils.token_usage import (
    empty_token_usage,
)
from translate_pdf.shared.model.translation import TranslationSpan
from translate_pdf.translate import translate as translate_module
from translate_pdf.translate.model.constant import CONTEXT_SAFETY_TOKENS
from translate_pdf.translate.model.metadata import (
    TranslatedPageMetadata,
    TranslationMetadata,
)
from translate_pdf.translate.model.text_batch import TranslationBatch
from translate_pdf.translate.model.translation_request_error import (
    TranslationRequestError,
)
from translate_pdf.translate.model.translation_response_error import (
    TranslationResponseError,
)
from translate_pdf.translate.providers.translation_provider import TranslationProvider


class FakeProvider(TranslationProvider):
    def __init__(
        self,
        responses: Sequence[dict[int, str] | Exception] = (),
        *,
        context_window_tokens: int | None = None,
        max_output_tokens: int | None = None,
    ) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[int, dict[int, str], str]] = []
        self._context_window_tokens = context_window_tokens
        self._max_output_tokens = max_output_tokens

    @property
    def name(self) -> str:
        return "fake"

    @property
    def model(self) -> str:
        return "fake/model"

    @property
    def context_window_tokens(self) -> int | None:
        return self._context_window_tokens

    @property
    def max_output_tokens(self) -> int | None:
        return self._max_output_tokens

    @property
    def cache_identity(self) -> bytes:
        return b"provider"

    def translate_batch(
        self, page_number: int, spans: dict[int, str], prompt: str
    ) -> dict[int, str]:
        self.calls.append((page_number, spans, prompt))
        if not self.responses:
            raise AssertionError("unexpected translation request")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _page(*source_texts: str, page_number: int = 3) -> PageMetadata:
    return PageMetadata(
        page_number,
        [
            TextMetadata(text, "Serif", "10px", BoundingBox(1, 2, 10, 4))
            for text in source_texts
        ],
    )


def _translation_batch(spans: dict[int, str], prompt: str) -> TranslationBatch:
    return TranslationBatch(spans, 3, 2, prompt)


def _patch_batches(
    monkeypatch: pytest.MonkeyPatch,
    *,
    split: bool = True,
) -> None:
    def batch_page_spans(page, prompt, model, context_window_tokens, max_output_tokens):
        spans = {
            index: span.text
            for index, span in enumerate(page.text)
            if span.text.strip()
        }
        return [_translation_batch(spans, prompt)] if spans else []

    monkeypatch.setattr(translate_module, "batch_page_spans", batch_page_spans)
    monkeypatch.setattr(
        translate_module,
        "estimate_translation_batch",
        lambda spans, page_number, prompt, model: _translation_batch(spans, prompt),
    )
    monkeypatch.setattr(
        translate_module,
        "split_translation_batch",
        lambda batch, page_number, prompt, model: (
            (
                _translation_batch(dict(list(batch.spans.items())[: len(batch.spans) // 2]), prompt),
                _translation_batch(dict(list(batch.spans.items())[len(batch.spans) // 2 :]), prompt),
            )
            if split and len(batch.spans) >= 2
            else None
        ),
    )


def test_page_building_same_language_and_empty_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _page("one", "two")
    provider = FakeProvider()

    same_language = translate_module._translate_page(page, "en", "en", provider)
    assert [span.translation.translation for span in same_language.text] == ["one", "two"]
    assert not provider.calls

    _patch_batches(monkeypatch)
    monkeypatch.setattr(translate_module, "batch_page_spans", lambda *args: [])
    empty = translate_module._translate_page(page, "en", "es", provider)
    assert [span.translation.translation for span in empty.text] == ["one", "two"]
    assert not provider.calls
    assert translate_module._format_split_path(()) == "root"
    assert translate_module._format_split_path(("left", "echo")) == "root > left > echo"


def test_page_translation_completes_batch_and_retains_single_echo_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_batches(monkeypatch)
    page = _page("hello", "world")
    provider = FakeProvider([{0: "hola", 1: "mundo"}])

    result = translate_module._translate_page(page, "en", "es", provider)

    assert [span.translation.translation for span in result.text] == ["hola", "mundo"]

    single = _page("hello")
    echo_provider = FakeProvider([{0: "hello"}])
    echoed = translate_module._translate_page(single, "en", "es", echo_provider)
    assert echoed.text[0].translation.warning is not None


def test_page_translation_retries_partial_responses_with_source_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_batches(monkeypatch)
    page = _page("one", "two")
    provider = FakeProvider(
        [
            TranslationResponseError("some IDs missing", translations={0: "uno"}),
            {1: "dos"},
        ]
    )

    result = translate_module._translate_page(page, "en", "es", provider)

    assert [span.translation.translation for span in result.text] == ["uno", "dos"]
    assert len(provider.calls) == 2
    assert provider.calls[1][2].startswith(provider.calls[0][2])
    assert "source_context" in provider.calls[1][2]


def test_source_echoes_are_retried_as_standalone_and_split_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_batches(monkeypatch)
    provider = FakeProvider([{0: "hola", 1: "world"}, {1: "hola"}])

    result = translate_module._translate_page(_page("hello", "world"), "en", "es", provider)

    assert [span.translation.translation for span in result.text] == ["hola", "hola"]
    assert len(provider.calls) == 2

    many = _page("a", "b", "c")
    split_provider = FakeProvider(
        [{0: "uno", 1: "b", 2: "c"}, {1: "dos"}, {2: "tres"}]
    )
    split_result = translate_module._translate_page(many, "en", "es", split_provider)
    assert [span.translation.translation for span in split_result.text] == ["uno", "dos", "tres"]
    assert len(split_provider.calls) == 3


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (RuntimeError("context window exceeded"), "provider context limit"),
        (RuntimeError("token repeat limit reached"), "provider output repetition limit"),
    ],
)
def test_context_and_repetition_errors_split_into_smaller_batches(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    reason: str,
) -> None:
    _patch_batches(monkeypatch)
    provider = FakeProvider([error, {0: "uno"}, {1: "dos"}])

    result = translate_module._translate_page(_page("one", "two"), "en", "es", provider)

    assert [span.translation.translation for span in result.text] == ["uno", "dos"]
    assert len(provider.calls) == 3
    assert reason


@pytest.mark.parametrize(
    ("error", "response_error"),
    [
        (RuntimeError("service failed"), False),
        (TranslationResponseError("invalid response", retryable=False), True),
    ],
)
def test_provider_failures_are_sanitized_into_request_errors(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    response_error: bool,
) -> None:
    _patch_batches(monkeypatch)
    provider = FakeProvider([error])
    page = _page("one", "two")

    with pytest.raises(translate_module.TranslationRequestError):
        translate_module._translate_page(page, "en", "es", provider)

    if not response_error:
        assert len(provider.calls) == 1


def test_single_span_that_cannot_split_raises_request_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_batches(monkeypatch)
    provider = FakeProvider([RuntimeError("context length exceeded")])
    page = _page("one")

    with pytest.raises(translate_module.TranslationRequestError, match="could not be processed"):
        translate_module._translate_page(page, "en", "es", provider)


def test_retryable_response_error_uses_provider_validation_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_batches(monkeypatch)
    provider = FakeProvider([TranslationResponseError("incomplete model response")])
    page = _page("one")

    with pytest.raises(
        translate_module.TranslationRequestError,
        match="incomplete model response",
    ):
        translate_module._translate_page(page, "en", "es", provider)


def test_restore_cached_page_checks_indices_and_empty_translations() -> None:
    page = _page("one", "two")
    valid: list[TranslationSpan] = [
        {"index": 0, "translation": "uno", "warning": None},
        {"index": 1, "translation": "dos", "warning": "review"},
    ]
    restored = translate_module._restore_cached_page(page, valid)
    assert restored is not None
    assert restored.text[1].translation.warning == "review"

    assert translate_module._restore_cached_page(page, valid[:1]) is None
    blank = [{"index": 0, "translation": "", "warning": None}, valid[1]]
    assert translate_module._restore_cached_page(page, blank) is None


def test_run_page_retranslates_an_invalid_cached_translation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _page("one")
    cached = SimpleNamespace(
        span_translations=[{"index": 0, "translation": "", "warning": None}]
    )
    monkeypatch.setattr(translate_module, "get_completed_translation", lambda _: cached)
    monkeypatch.setattr(translate_module, "begin_translation", lambda _: None)
    monkeypatch.setattr(translate_module, "save_translation", lambda *args: None)
    _patch_batches(monkeypatch)
    provider = FakeProvider([{0: "uno"}])

    translated, reused = translate_module._translate_run_page(
        page,
        _source(),
        4,
        "en",
        "es",
        provider,
        False,
        progress=1,
        total_pages=1,
    )

    assert not reused
    assert translated.text[0].translation.translation == "uno"


def test_queue_smaller_batches_preserves_left_then_right_request_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_batches(monkeypatch)
    provider = FakeProvider()
    batch = _translation_batch({0: "one", 1: "two"}, "prompt")
    pending: list[translate_module.PendingTranslationBatch] = []

    translate_module._queue_smaller_batches(
        pending,
        (batch, 2, ("echo",)),
        4,
        3,
        _page("one", "two"),
        "prompt",
        provider,
        "retry",
        0.2,
    )

    assert pending[0][0].spans == {1: "two"}
    assert pending[1][0].spans == {0: "one"}
    assert pending[0][2] == ("echo", "right")

    _patch_batches(monkeypatch, split=False)
    unsplittable_page = _page("one")
    unsplittable_batch = _translation_batch({0: "one"}, "prompt")
    with pytest.raises(ValueError, match="span 0"):
        translate_module._queue_smaller_batches(
            [],
            (unsplittable_batch, 1, ()),
            1,
            1,
            unsplittable_page,
            "prompt",
            provider,
            "retry",
            0,
        )
    cause = RuntimeError("failed")
    retry_batch = _translation_batch({0: "one"}, "prompt")
    retry_page = _page("one")
    with pytest.raises(ValueError) as raised:
        translate_module._queue_smaller_batches(
            [],
            (retry_batch, 1, ()),
            1,
            1,
            retry_page,
            "prompt",
            provider,
            "retry",
            0,
            cause,
        )
    assert raised.value.__cause__ is cause


def _ocr_metadata(page: PageMetadata | None = None) -> Ocr2PdfMetadata:
    return Ocr2PdfMetadata(
        5,
        9,
        "fake",
        0.1,
        True,
        False,
        "OK",
        [],
        [],
        empty_token_usage(),
        [] if page is None else [page],
    )


def _source() -> TranslationPageSource:
    return TranslationPageSource(2, 1)


def _result(
    model: str = "fake/model",
    source_language: str = "en",
    target_language: str = "es",
    *,
    cached_pages: int = 0,
    translated_pages: int = 1,
    pages: list[TranslatedPageMetadata] | None = None,
) -> TranslationMetadata:
    return TranslationMetadata(
        model,
        source_language,
        target_language,
        0.1,
        True,
        "OK",
        [],
        [],
        empty_token_usage(),
        cached_pages,
        translated_pages,
        pages or [],
    )


def _patch_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    page: PageMetadata | None = None,
    source: TranslationPageSource | None = None,
) -> dict[str, list[object]]:
    calls: dict[str, list[object]] = {"begun": [], "saved": [], "failed": [], "reports": []}
    monkeypatch.setattr(translate_module, "get_processing_run_path", lambda _: tmp_path / "run")
    monkeypatch.setattr(translate_module, "get_translation_path", lambda path: path / "translation.json")
    monkeypatch.setattr(translate_module, "get_processing_run_step_result", lambda *args: {})
    monkeypatch.setattr(translate_module, "deserialize_ocr_metadata", lambda value, run_id: _ocr_metadata(page))
    monkeypatch.setattr(translate_module, "get_translation_page_sources", lambda _: {} if page is None or source is None else {page.page: source})
    monkeypatch.setattr(translate_module, "get_target_language_id", lambda language: 12)
    monkeypatch.setattr(translate_module, "hash_translation_source", lambda _: b"source")
    monkeypatch.setattr(translate_module, "get_completed_translation", lambda _: None)
    monkeypatch.setattr(translate_module, "begin_translation", lambda key: calls["begun"].append(key))
    monkeypatch.setattr(translate_module, "save_translation", lambda key, value: calls["saved"].append(value))
    monkeypatch.setattr(translate_module, "fail_translation", lambda key, detail: calls["failed"].append(detail))
    monkeypatch.setattr(
        translate_module,
        "write_translation_metadata",
        lambda output_file, model, source_language, target_language, duration, cached_pages, translated_pages, pages, **kwargs: _result(
            model,
            source_language,
            target_language,
            cached_pages=cached_pages,
            translated_pages=translated_pages,
            pages=pages,
        ),
    )
    monkeypatch.setattr(translate_module, "write_translation_step_report", lambda *args, **kwargs: calls["reports"].append((args, kwargs)))
    return calls


def test_run_translate_step_translates_pages_and_writes_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = _page("one")
    calls = _patch_run(monkeypatch, tmp_path, page=page, source=_source())
    provider = FakeProvider([{0: "uno"}])
    _patch_batches(monkeypatch)

    result = translate_module.run_translate_step(
        5, " EN ", " ES ", provider=provider, write_artifacts=False
    )

    assert result.success
    assert result.translated_pages == 1
    assert len(calls["begun"]) == len(calls["saved"]) == 1
    assert calls["reports"][-1][0][1] == tmp_path / "run" / "translation.json"
    assert provider.calls[0][0] == page.page


def test_run_translate_step_reuses_complete_cached_translation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = _page("one")
    calls = _patch_run(monkeypatch, tmp_path, page=page, source=_source())
    cached = SimpleNamespace(
        span_translations=[{"index": 0, "translation": "uno", "warning": None}]
    )
    monkeypatch.setattr(translate_module, "get_completed_translation", lambda _: cached)
    provider = FakeProvider()

    translate_module.run_translate_step(5, "en", "es", provider=provider)

    assert not calls["begun"]
    assert not calls["saved"]
    assert calls["reports"][-1][0][5:7] == (1, 0)


@pytest.mark.parametrize(
    ("page_sources", "success", "low_confidence_pages", "expected_error"),
    [
        ({}, True, [], RuntimeError),
        ({1: TranslationPageSource(2, 1)}, False, [], ValueError),
        ({1: TranslationPageSource(2, 1)}, True, [1], ValueError),
    ],
)
def test_run_translate_step_rejects_missing_or_ineligible_ocr_pages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    page_sources: dict[int, TranslationPageSource],
    success: bool,
    low_confidence_pages: list[int],
    expected_error: type[Exception],
) -> None:
    page = _page("one", page_number=1)
    _patch_run(monkeypatch, tmp_path, page=page, source=_source())
    ocr_step = replace(
        _ocr_metadata(page),
        success=success,
        low_confidence_pages=low_confidence_pages,
    )
    monkeypatch.setattr(translate_module, "deserialize_ocr_metadata", lambda value, run_id: ocr_step)
    monkeypatch.setattr(translate_module, "get_translation_page_sources", lambda _: page_sources)
    provider = FakeProvider()

    with pytest.raises(expected_error):
        translate_module.run_translate_step(5, "en", "es", provider=provider)


@pytest.mark.parametrize("source_language", ["", "x" * 36, "日本語"])
def test_run_translate_step_requires_ascii_source_language(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source_language: str,
) -> None:
    _patch_run(monkeypatch, tmp_path, page=_page("one"), source=_source())
    provider = FakeProvider()
    with pytest.raises(ValueError, match="ASCII language tag"):
        translate_module.run_translate_step(
            5, source_language, "es", provider=provider
        )


def test_run_translate_step_validates_context_window_and_can_skip_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    too_small = FakeProvider(context_window_tokens=100, max_output_tokens=100 - CONTEXT_SAFETY_TOKENS)
    with pytest.raises(ValueError, match="leave room"):
        translate_module.run_translate_step(5, "en", "es", provider=too_small)

    page = _page("one")
    calls = _patch_run(monkeypatch, tmp_path, page=page, source=_source())
    monkeypatch.setattr(
        translate_module,
        "get_completed_translation",
        lambda _: pytest.fail("cache lookup must be skipped"),
    )
    _patch_batches(monkeypatch)
    provider = FakeProvider([{0: "uno"}])
    translate_module.run_translate_step(5, "en", "es", provider=provider, no_cache=True)
    assert calls["saved"]


def test_run_translate_step_records_page_failure_and_preserves_request_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _patch_run(monkeypatch, tmp_path, page=_page("one"), source=_source())
    failure = TranslationRequestError("safe provider failure")
    monkeypatch.setattr(
        translate_module,
        "_translate_page",
        lambda *args: (_ for _ in ()).throw(failure),
    )
    monkeypatch.setattr(
        translate_module,
        "fail_translation",
        lambda key, detail: (_ for _ in ()).throw(psycopg2.Error("offline")),
    )
    provider = FakeProvider()

    with pytest.raises(TranslationRequestError) as raised:
        translate_module.run_translate_step(5, "en", "es", provider=provider)

    assert raised.value is failure
    assert calls["reports"][-1][0][4] == ["safe provider failure"]


def test_run_translate_step_wraps_unexpected_page_failure_and_writes_error_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_run(monkeypatch, tmp_path, page=_page("one"), source=_source())
    failure = ValueError("bad translation")
    monkeypatch.setattr(
        translate_module,
        "_translate_page",
        lambda *args: (_ for _ in ()).throw(failure),
    )
    monkeypatch.setattr(translate_module, "fail_translation", lambda *args: None)
    provider = FakeProvider()

    with pytest.raises(ValueError) as raised:
        translate_module.run_translate_step(5, "en", "es", provider=provider)

    assert raised.value is failure


def test_run_translate_step_uses_factory_when_no_provider_is_passed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_run(monkeypatch, tmp_path, page=None)
    provider = FakeProvider()
    created: list[object] = []
    monkeypatch.setattr(
        translate_module.TranslationProviderFactory,
        "create",
        lambda provider_type, config: created.append(config) or provider,
    )

    result = translate_module.run_translate_step(5, "en", "es", model="chosen/model")

    assert result.success
    assert created[0].model == "chosen/model"
