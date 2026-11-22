import base64

import pymupdf
import pytest
from PIL import Image

from translate_pdf.shared.image.utils import llm_image


def test_bounded_image_dimensions_and_invalid_values() -> None:
    assert llm_image._bounded_size(100, 50) == (100, 50)
    width, height = llm_image._bounded_size(20000, 10000, max_dimension=1000)
    assert max(width, height) <= 1000
    with pytest.raises(ValueError):
        llm_image._bounded_size(0, 1)


def test_image_encoder_uses_png_jpeg_and_byte_reduction() -> None:
    image = Image.new("RGB", (40, 30), color=(200, 50, 80))
    png, png_type = llm_image._encode_image(image, max_bytes=10000)
    assert png_type == "image/png"
    assert png.startswith(b"\x89PNG")
    noisy = Image.effect_noise((512, 512), 100).convert("RGB")
    jpeg, jpeg_type = llm_image._encode_image(noisy, max_bytes=150000)
    assert jpeg_type == "image/jpeg"
    assert jpeg.startswith(b"\xff\xd8")
    with pytest.raises(ValueError, match="byte limit"):
        llm_image._encode_image(Image.new("RGB", (1, 1)), max_bytes=0)
    with pytest.raises(ValueError, match="byte limit"):
        llm_image._encode_image(image, max_bytes=0)
    noisy.close()
    image.close()


def test_page_image_rendering_uses_model_limits_and_data_urls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=100, height=100)
    page.draw_rect(pymupdf.Rect(0, 0, 100, 100), fill=(0.2, 0.3, 0.4))
    with pytest.raises(ValueError, match="DPI"):
        llm_image.render_llm_page_image(page, 0)

    monkeypatch.setattr(llm_image, "LLM_IMAGE_MAX_DIMENSION", 32)
    monkeypatch.setattr(llm_image, "LLM_IMAGE_MAX_BYTES", 100000)
    normal = llm_image.render_llm_page_image(page, 72, model="local/model")
    assert normal.startswith("data:image/png;base64,")
    image_data = base64.b64decode(normal.split(",", maxsplit=1)[1])
    assert image_data.startswith(b"\x89PNG")

    monkeypatch.setattr(llm_image, "LLM_IMAGE_OPENAI_MAX_DIMENSION", 48)
    monkeypatch.setattr(llm_image, "LLM_IMAGE_OPENAI_MAX_BYTES", 100000)
    openai = llm_image.render_llm_page_image(page, 72, model="openai/gpt-4o")
    assert openai.startswith("data:image/png;base64,")

    monkeypatch.setattr(llm_image, "LLM_IMAGE_MAX_DIMENSION", 2048)
    small_page = document.new_page(width=10, height=10)
    unchanged_size = llm_image.render_llm_page_image(small_page, 72)
    assert unchanged_size.startswith("data:image/png;base64,")
    page = document[0]
    monkeypatch.setattr(llm_image, "_encode_image", lambda image, *, max_bytes: (b"jpeg", "image/jpeg"))
    jpeg = llm_image.render_llm_page_image(page, 72)
    assert jpeg.startswith("data:image/jpeg;base64,")
    document.close()


def test_image_bound_reduces_pathological_aspect_ratios() -> None:
    width, height = llm_image._bounded_size(1_000_000_000, 1, max_dimension=1_000_000_000)
    patches = (
        (width + llm_image.LLM_IMAGE_PATCH_SIZE - 1) // llm_image.LLM_IMAGE_PATCH_SIZE
    ) * ((height + llm_image.LLM_IMAGE_PATCH_SIZE - 1) // llm_image.LLM_IMAGE_PATCH_SIZE)
    assert patches <= llm_image.LLM_IMAGE_MAX_PATCHES
