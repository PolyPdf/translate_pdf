import pymupdf

from ..model.constant import OCRConfig


def needs_ocr(page: pymupdf.Page, text: str) -> bool:
    if len(text.strip()) >= OCRConfig.MINIMUM_EXTRACTED_TEXT_LENGTH:
        return False

    if len(page.get_drawings()) >= OCRConfig.MINIMUM_DRAWING_COUNT_FOR_OCR:
        return True

    images = page.get_images(full=True)
    if not images:
        return False
    if not text.strip():
        return True

    page_area = page.rect.width * page.rect.height
    return any(
        image_rect.width * image_rect.height / page_area
        >= OCRConfig.MINIMUM_IMAGE_COVERAGE_FOR_OCR
        for image in images
        for image_rect in page.get_image_rects(image[0])
    )
