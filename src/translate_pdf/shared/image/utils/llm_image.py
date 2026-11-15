import base64
import logging
from io import BytesIO
from math import ceil, sqrt

import pymupdf
from PIL import Image

from ..model.constant import (
    LLM_IMAGE_BYTE_RESIZE_FACTOR,
    LLM_IMAGE_JPEG_QUALITY,
    LLM_IMAGE_JPEG_SUBSAMPLING,
    LLM_IMAGE_MAX_BYTES,
    LLM_IMAGE_MAX_DIMENSION,
    LLM_IMAGE_MAX_PATCHES,
    LLM_IMAGE_OPENAI_MAX_BYTES,
    LLM_IMAGE_OPENAI_MAX_DIMENSION,
    LLM_IMAGE_OPENAI_MODEL_PREFIXES,
    LLM_IMAGE_PATCH_SIZE,
    LLM_IMAGE_PNG_COMPRESSION,
    LLM_IMAGE_REDUCING_GAP,
    PDF_POINTS_PER_INCH,
)

logger = logging.getLogger(__name__)


def render_llm_page_image(
    page: pymupdf.Page, dpi: int, *, model: str | None = None
) -> str:
    """Render a bounded page image and encode it entirely in memory."""
    if dpi < 1:
        raise ValueError("LLM image DPI must be positive")
    max_dimension = LLM_IMAGE_MAX_DIMENSION
    max_bytes = LLM_IMAGE_MAX_BYTES
    if (model or "").removeprefix("openai/").startswith(LLM_IMAGE_OPENAI_MODEL_PREFIXES):
        max_dimension = LLM_IMAGE_OPENAI_MAX_DIMENSION
        max_bytes = LLM_IMAGE_OPENAI_MAX_BYTES
    requested_width = ceil(page.rect.width * dpi / PDF_POINTS_PER_INCH)
    requested_height = ceil(page.rect.height * dpi / PDF_POINTS_PER_INCH)
    width, height = _bounded_size(
        requested_width, requested_height, max_dimension=max_dimension
    )
    # Bound rasterization itself so unusually large pages cannot allocate an
    # unrestricted pixmap before Pillow gets a chance to downscale it.
    zoom = dpi / PDF_POINTS_PER_INCH * min(
        width / requested_width, height / requested_height
    )
    pixmap = page.get_pixmap(
        matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False
    )
    with Image.frombytes(
        "RGB", (pixmap.width, pixmap.height), pixmap.samples
    ) as image:
        # Native rasterization rounds dimensions up. Recheck the decoded pixel
        # dimensions, including patch rounding at the image edges.
        image.thumbnail(
            _bounded_size(image.width, image.height, max_dimension=max_dimension),
            Image.Resampling.LANCZOS,
            reducing_gap=LLM_IMAGE_REDUCING_GAP,
        )
        content, media_type = _encode_image(image, max_bytes=max_bytes)
        if (
            image.size != (requested_width, requested_height)
            or media_type == "image/jpeg"
        ):
            logger.info(
                "LLM page image adjusted requested_pixels: %sx%s "
                "sent_pixels: %sx%s encoded_bytes: %s media_type: %s",
                requested_width,
                requested_height,
                image.width,
                image.height,
                len(content),
                media_type,
            )
    return f"data:{media_type};base64," + base64.b64encode(content).decode("ascii")


def _bounded_size(
    width: int, height: int, *, max_dimension: int = LLM_IMAGE_MAX_DIMENSION
) -> tuple[int, int]:
    if width < 1 or height < 1:
        raise ValueError("LLM image dimensions must be positive")
    scale = min(
        1.0,
        max_dimension / width,
        max_dimension / height,
        sqrt(LLM_IMAGE_MAX_PATCHES * LLM_IMAGE_PATCH_SIZE**2 / (width * height)),
    )
    bounded_width = max(1, int(width * scale))
    bounded_height = max(1, int(height * scale))
    patches = ceil(bounded_width / LLM_IMAGE_PATCH_SIZE) * ceil(
        bounded_height / LLM_IMAGE_PATCH_SIZE
    )
    while patches > LLM_IMAGE_MAX_PATCHES:
        scale *= sqrt(LLM_IMAGE_MAX_PATCHES / patches)
        bounded_width = max(1, int(width * scale))
        bounded_height = max(1, int(height * scale))
        patches = ceil(bounded_width / LLM_IMAGE_PATCH_SIZE) * ceil(
            bounded_height / LLM_IMAGE_PATCH_SIZE
        )
    return bounded_width, bounded_height


def _encode_image(
    image: Image.Image, *, max_bytes: int = LLM_IMAGE_MAX_BYTES
) -> tuple[bytes, str]:
    with BytesIO() as output:
        image.save(output, format="PNG", compress_level=LLM_IMAGE_PNG_COMPRESSION)
        content = output.getvalue()
    if len(content) <= max_bytes:
        return content, "image/png"
    while True:
        with BytesIO() as output:
            image.save(
                output,
                format="JPEG",
                quality=LLM_IMAGE_JPEG_QUALITY,
                subsampling=LLM_IMAGE_JPEG_SUBSAMPLING,
            )
            content = output.getvalue()
        if len(content) <= max_bytes:
            return content, "image/jpeg"
        # Reduce pixel count in proportion to the remaining byte budget.
        scale = min(
            LLM_IMAGE_BYTE_RESIZE_FACTOR, sqrt(max_bytes / len(content))
        )
        size = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
        if size == image.size:
            raise ValueError("LLM image cannot fit within the encoded byte limit")
        image.thumbnail(
            size, Image.Resampling.LANCZOS, reducing_gap=LLM_IMAGE_REDUCING_GAP
        )
