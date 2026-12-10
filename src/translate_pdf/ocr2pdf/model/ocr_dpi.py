"""OCR rasterization resolution choices exposed by the SDK."""

from enum import IntEnum


class OCRDpi(IntEnum):
    """DPI presets used when rasterizing PDF pages for OCR."""

    LOW = 150
    MEDIUM_LOW = 200
    MEDIUM = 300
    MEDIUM_HIGH = 450
    HIGH = 600
