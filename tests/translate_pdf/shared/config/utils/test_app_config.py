from translate_pdf.shared.config.model.app_config import AppConfig
from translate_pdf.shared.config.utils.app_config import summarize_app_config


def test_summarize_app_config_returns_public_settings() -> None:
    summary = summarize_app_config(AppConfig())

    assert summary["document"]["name"] == AppConfig().document_name
    assert summary["paths"]["input"] == AppConfig().input_directory.as_posix()
    assert "API_KEY_LLM" not in str(summary)
