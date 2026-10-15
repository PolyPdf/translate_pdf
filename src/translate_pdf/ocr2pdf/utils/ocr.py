import pymupdf

from ..model.ocr_config import OCRConfig


def needs_ocr(
    page: pymupdf.Page,
    text: str,
    ocr_config: type[OCRConfig],
) -> bool:
    return get_ocr_reason(page, text, ocr_config) is not None


def get_ocr_reason(
    page: pymupdf.Page,
    text: str,
    ocr_config: type[OCRConfig],
) -> str | None:
    text_length = len(text.strip())
    if text_length >= ocr_config.MINIMUM_EXTRACTED_TEXT_LENGTH:
        return None

    drawing_count = len(page.get_drawings())
    if drawing_count >= ocr_config.MINIMUM_DRAWING_COUNT_FOR_OCR:
        return (
            f"text_length={text_length} < "
            f"minimum_text_length={ocr_config.MINIMUM_EXTRACTED_TEXT_LENGTH}; "
            f"drawing_count={drawing_count} >= "
            f"minimum_drawing_count={ocr_config.MINIMUM_DRAWING_COUNT_FOR_OCR}"
        )

    images = page.get_images(full=True)
    if not images:
        return None
    if not text.strip():
        return f"text_length=0 and image_count={len(images)}"

    page_area = page.rect.width * page.rect.height
    max_image_coverage = max(
        (
            image_rect.width * image_rect.height / page_area
            for image in images
            for image_rect in page.get_image_rects(image[0])
        ),
        default=0.0,
    )
    if max_image_coverage >= ocr_config.MINIMUM_IMAGE_COVERAGE_FOR_OCR:
        return (
            f"text_length={text_length} < "
            f"minimum_text_length={ocr_config.MINIMUM_EXTRACTED_TEXT_LENGTH}; "
            f"max_image_coverage={max_image_coverage:.3f} >= "
            f"minimum_image_coverage={ocr_config.MINIMUM_IMAGE_COVERAGE_FOR_OCR}"
        )
    return None
