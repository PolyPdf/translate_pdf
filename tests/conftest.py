import os

import pymupdf
import pytest

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")


@pytest.fixture
def pdf_content() -> bytes:
    with pymupdf.open() as document:
        document.new_page()
        return document.tobytes()
