"""Languages exposed by the SDK."""

from enum import StrEnum

from .constant import OCR_CODES_BY_TAG


class Language(StrEnum):
    """A document language, valued by the tag used for translation.

    Each processing step takes the code it needs from the same member.
    """

    ARABIC = "ar-SA"
    ARABIC_EGYPT = "ar-EG"
    BENGALI = "bn-IN"
    BULGARIAN = "bg-BG"
    CATALAN = "ca-ES"
    CHINESE_SIMPLIFIED = "zh-CN"
    CHINESE_TRADITIONAL = "zh-TW"
    CROATIAN = "hr-HR"
    CZECH = "cs-CZ"
    DANISH = "da-DK"
    DUTCH = "nl-NL"
    ENGLISH = "eng"
    ESTONIAN = "et-EE"
    FILIPINO = "fil-PH"
    FINNISH = "fi-FI"
    FRENCH = "fr-FR"
    FRENCH_CANADA = "fr-CA"
    GERMAN = "de-DE"
    GREEK = "el-GR"
    GUJARATI = "gu-IN"
    HEBREW = "he-IL"
    HINDI = "hi-IN"
    HUNGARIAN = "hu-HU"
    ICELANDIC = "is-IS"
    INDONESIAN = "id-ID"
    ITALIAN = "it-IT"
    JAPANESE = "jpn"
    KANNADA = "kn-IN"
    KOREAN = "ko-KR"
    LATVIAN = "lv-LV"
    LITHUANIAN = "lt-LT"
    MALAYALAM = "ml-IN"
    MARATHI = "mr-IN"
    NORWEGIAN = "no-NO"
    PERSIAN = "fa-IR"
    POLISH = "pl-PL"
    PORTUGUESE = "pt-PT"
    PORTUGUESE_BRAZIL = "pt-BR"
    PUNJABI = "pa-IN"
    ROMANIAN = "ro-RO"
    RUSSIAN = "ru-RU"
    SERBIAN = "sr-RS"
    SLOVAK = "sk-SK"
    SLOVENIAN = "sl-SI"
    SPANISH = "spa"
    SPANISH_MEXICO = "es-MX"
    SWAHILI = "sw-KE"
    SWAHILI_TANZANIA = "sw-TZ"
    SWEDISH = "sv-SE"
    TAMIL = "ta-IN"
    TELUGU = "te-IN"
    THAI = "th-TH"
    TURKISH = "tr-TR"
    UKRAINIAN = "uk-UA"
    URDU = "ur-PK"
    VIETNAMESE = "vi-VN"
    ZULU = "zu-ZA"

    @property
    def ocr_code(self) -> str:
        """Return the Tesseract code used by the OCR engines."""
        return OCR_CODES_BY_TAG.get(self.value, self.value)
