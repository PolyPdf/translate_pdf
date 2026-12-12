from pathlib import Path

from ...language.model.language import Language

DATABASE_CONNECTION_MAX_RETRIES = 3
DATABASE_CONNECTION_RETRY_DELAY_SECONDS = 1
DEFAULT_DOCUMENT_NAME = "MULTIPLE_PAGE_SCANNED"
DEFAULT_TARGET_LANGUAGE = Language.ENGLISH
PROJECT_ROOT = Path(__file__).resolve().parents[5]
DEFAULT_END2END_RESULTS_DIRECTORY = PROJECT_ROOT / "data" / "end2end"
DEFAULT_END2END_MANIFEST = (
    PROJECT_ROOT / "src" / "translate_pdf" / "end2end" / "samples" / "suite.json"
)
