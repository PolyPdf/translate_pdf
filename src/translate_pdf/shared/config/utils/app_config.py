from ...litellm.model.llm_config import LlmConfig
from ..model.app_config import AppConfig


def summarize_app_config(config: AppConfig) -> dict[str, object]:
    """Return credential-free settings for run metadata and benchmark records."""

    def llm_summary(llm: LlmConfig | None) -> dict[str, object] | None:
        if llm is None:
            return None
        return {
            "model": llm.model,
            "contextWindowTokens": llm.context_window_tokens,
            "maxOutputTokens": llm.max_output_tokens,
        }

    return {
        "document": {
            "name": config.document_name,
            "sourceLanguage": config.source_language or config.ocr.ocr_language.value,
            "targetLanguage": config.target_language,
        },
        "paths": {
            "input": config.input_directory.as_posix(),
            "output": config.output_directory.as_posix(),
        },
        "noCache": config.no_cache,
        "writeArtifacts": config.write_artifacts,
        "ocr": {
            "provider": config.ocr_provider.value,
            "language": config.ocr.ocr_language.value,
            "dpi": config.ocr.ocr_dpi.name.casefold(),
            "llm": llm_summary(config.ocr.llm_ocr),
        },
        "translation": {
            "provider": config.translation_provider.value,
            **(llm_summary(config.translation) or {}),
        },
        "text2pdf": {
            "llm": llm_summary(config.text2pdf.llm),
            "layout": llm_summary(config.text2pdf.layout),
            "fontSelection": llm_summary(config.text2pdf.font_selection),
            "preserveStyle": config.text2pdf.preserve_style,
            "fontFamily": config.text2pdf.font_family,
            "fontSize": config.text2pdf.font_size,
            "fontsDirectory": config.text2pdf.fonts_directory.as_posix(),
        },
    }
