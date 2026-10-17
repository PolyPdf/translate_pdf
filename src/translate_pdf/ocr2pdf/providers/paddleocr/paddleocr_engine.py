from collections.abc import Iterable
from importlib import import_module
from typing import Protocol, SupportsFloat, cast

import numpy as np
from numpy.typing import NDArray

PaddleBox = list[tuple[float, float]]
PaddleOCRResult = tuple[PaddleBox, str, float]

_LANGUAGE_MAPPING = {
    "eng": "en",
    "jpn": "japan",
    "spa": "es",
}


class _PaddleResult(Protocol):
    def __getitem__(self, key: str, /) -> object: ...


class _PaddleOCR(Protocol):
    def __init__(self, **kwargs: object) -> None: ...

    def predict(self, image: NDArray[np.uint8]) -> list[object]: ...


_ENGINES: dict[str, _PaddleOCR] = {}


def full_ocr(
    image: NDArray[np.uint8],
    language: str,
) -> list[PaddleOCRResult]:
    result = _run_ocr(image, language)
    boxes = _read_items(result, "rec_polys")
    texts = _read_items(result, "rec_texts")
    scores = _read_items(result, "rec_scores")
    return [
        (_to_box(box), str(text), _to_float(score))
        for box, text, score in zip(boxes, texts, scores, strict=False)
        if str(text).strip()
    ]


def detection_only(
    image: NDArray[np.uint8],
    language: str,
) -> list[tuple[PaddleBox, float]]:
    result = _run_ocr(image, language)
    boxes = _read_items(result, "rec_polys")
    scores = _read_items(result, "rec_scores")
    return [
        (_to_box(box), _to_float(score))
        for box, score in zip(boxes, scores, strict=False)
    ]


def _run_ocr(
    image: NDArray[np.uint8],
    language: str,
) -> _PaddleResult:
    paddle_language = _LANGUAGE_MAPPING.get(language, language)
    engine = _ENGINES.get(paddle_language)
    if engine is None:
        paddle_ocr_class_name = "PaddleOCR"
        paddle_ocr_type = cast(
            type[_PaddleOCR],
            getattr(import_module("paddleocr"), paddle_ocr_class_name),
        )
        engine = paddle_ocr_type(
            lang=paddle_language,
            device="cpu",
            # PaddlePaddle 3.3 currently fails on Windows when oneDNN is enabled.
            enable_mkldnn=False,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
        _ENGINES[paddle_language] = engine
    results = engine.predict(image)
    if not results:
        raise RuntimeError("PaddleOCR returned no result")
    return cast(_PaddleResult, results[0])


def _read_items(result: _PaddleResult, key: str) -> list[object]:
    value = result[key]
    if isinstance(value, (str, bytes)):
        raise TypeError(f"PaddleOCR field {key} is not a sequence")
    try:
        return list(cast(Iterable[object], value))
    except TypeError as error:
        raise TypeError(f"PaddleOCR field {key} is not iterable") from error


def _to_box(value: object) -> PaddleBox:
    points = _to_items(value)
    box = [
        (
            float(cast(SupportsFloat, point_values[0])),
            float(cast(SupportsFloat, point_values[1])),
        )
        for point in points
        if (point_values := _to_items(point)) and len(point_values) >= 2
    ]
    if len(box) < 4:
        raise RuntimeError("PaddleOCR returned an invalid text box")
    return box


def _to_items(value: object) -> list[object]:
    if isinstance(value, (str, bytes)):
        return []
    try:
        return list(cast(Iterable[object], value))
    except TypeError:
        return []


def _to_float(value: object) -> float:
    try:
        return float(cast(SupportsFloat, value))
    except (TypeError, ValueError) as error:
        raise RuntimeError("PaddleOCR returned an invalid confidence score") from error
