OCR2PDF_FEATURE_NAME = "ocr2pdf"
STEP_FILE_NAME = "ocr2pdf.json"


class OCRConfig:
    OCR_LANGUAGE = "eng"  # Language used by the OCR engine.
    OCR_DPI = 300  # Resolution used when rendering pages for OCR.

    # OCR is skipped when the extracted text reaches this length.
    MINIMUM_EXTRACTED_TEXT_LENGTH = 100
    # OCR is forced when the page contains at least this many drawings.
    MINIMUM_DRAWING_COUNT_FOR_OCR = 100
    # OCR is forced when an image covers at least this page fraction.
    MINIMUM_IMAGE_COVERAGE_FOR_OCR = 0.5
