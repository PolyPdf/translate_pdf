import hashlib
from pathlib import Path

import pytest

from translate_pdf.shared.config.model.app_config import AppConfig
from translate_pdf.shared.database.model.cached_pdf import CachedPdf
from translate_pdf.shared.output.utils import output
from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf
from translate_pdf.text2pdf.utils import final_pdf_cache


def test_output_paths_and_write_only_document_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    input_file = tmp_path / "source.PDF"
    input_file.write_bytes(b"original document")
    output_directory = tmp_path / "output"
    assert output.generate_output_path(output_directory) == output_directory
    run_path = output.generate_run_path(output_directory)
    assert run_path.parent == output_directory
    file_hash = hashlib.sha256(input_file.read_bytes()).digest()
    cached_path = output.get_document_file_path(input_file, output_directory, file_hash)
    assert cached_path.suffix == ".pdf"
    assert output.store_document_file(input_file, output_directory, file_hash) == cached_path
    assert cached_path.is_file()
    monkeypatch.setattr(output, "_sha256_file", lambda path: file_hash)
    assert output.store_document_file(input_file, output_directory, file_hash) == cached_path
    assert output.get_output_file_name(run_path, "feature", "item").name == "item.txt"
    no_parent = output.get_output_file_name(run_path, "other", "item", create_parent=False)
    assert not no_parent.parent.exists()
    assert output._sha256_file(input_file) == file_hash


def test_final_pdf_cache_key_settings_and_public_projection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pdf_content: bytes
) -> None:
    source_pdf = tmp_path / "input.pdf"
    source_pdf.write_bytes(pdf_content)
    font_file = tmp_path / "font.ttf"
    font_file.write_bytes(b"font data")
    config = AppConfig()
    monkeypatch.setattr(final_pdf_cache, "load_font_assets", lambda directory: ())
    config = AppConfig(
        text2pdf=config.text2pdf.__class__(font_family=str(font_file)),
        ocr=config.ocr,
        translation=config.translation,
    )
    settings = final_pdf_cache.build_final_pdf_cache_settings(source_pdf, config)
    assert settings["source"] == hashlib.sha256(source_pdf.read_bytes()).hexdigest()
    assert settings["fonts"] == [
        {"name": font_file.name, "sha256": hashlib.sha256(font_file.read_bytes()).hexdigest()}
    ]
    assert final_pdf_cache.build_final_pdf_cache_key(source_pdf, config)
    missing_font_config = AppConfig(
        text2pdf=config.text2pdf.__class__(font_family=str(tmp_path / "missing.ttf")),
        ocr=config.ocr,
        translation=config.translation,
    )
    assert final_pdf_cache.build_final_pdf_cache_settings(
        source_pdf, missing_font_config
    )["fonts"] == []
    default_font_settings = final_pdf_cache.build_final_pdf_cache_settings(
        source_pdf, AppConfig()
    )
    assert default_font_settings["fonts"] == []
    with_workers = {"ocr": {"max_workers": 1, "model": "x"}, "value": 1}
    without_workers = {"ocr": {"max_workers": 9, "model": "x"}, "value": 1}
    assert final_pdf_cache.hash_final_pdf_cache_settings(with_workers) == final_pdf_cache.hash_final_pdf_cache_settings(without_workers)
    assert final_pdf_cache.hash_final_pdf_cache_settings({"ocr": None})
    assert final_pdf_cache.public_settings(config.text2pdf.llm) is None
    assert final_pdf_cache.public_settings(("first", "second")) == ["first", "second"]
    assert final_pdf_cache.public_settings(config.text2pdf).get("font_family") == str(font_file)
    assert "api_key" not in final_pdf_cache.public_settings(config.translation)
    with pytest.raises(TypeError):
        final_pdf_cache.public_settings(object())
    monkeypatch.setattr(final_pdf_cache, "public_settings", lambda value: [])
    with pytest.raises(TypeError, match="must be a mapping"):
        final_pdf_cache.build_final_pdf_cache_settings(source_pdf, config)


def test_database_backed_final_pdf_cache_hit_miss_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cached_path = tmp_path / "write-only.pdf"
    real_write_cached_pdf = final_pdf_cache._write_cached_pdf
    writes: list[tuple[Path, str, bytes]] = []
    monkeypatch.setattr(final_pdf_cache, "_write_cached_pdf", lambda directory, key, content: writes.append((directory, key, content)) or cached_path)
    monkeypatch.setattr(final_pdf_cache, "get_cached_pdf", lambda key: None)
    assert final_pdf_cache.find_cached_final_pdf(tmp_path, "a") is None
    valid_content = b"%PDF-valid"
    valid = CachedPdf(
        content=valid_content,
        sha256=hashlib.sha256(valid_content).digest(),
        page_count=1,
    )
    monkeypatch.setattr(final_pdf_cache, "get_cached_pdf", lambda key: valid)
    assert final_pdf_cache.find_cached_final_pdf(tmp_path, "b") == cached_path
    assert writes[-1] == (tmp_path, "b", valid_content)
    for cached in (
        CachedPdf(b"%PDF-x", b"wrong", 1),
        CachedPdf(b"not pdf", hashlib.sha256(b"not pdf").digest(), 1),
        CachedPdf(b"%PDF-empty", hashlib.sha256(b"%PDF-empty").digest(), 0),
    ):
        monkeypatch.setattr(final_pdf_cache, "get_cached_pdf", lambda key, value=cached: value)
        assert final_pdf_cache.find_cached_final_pdf(tmp_path, "bad") is None

    save_calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(final_pdf_cache, "save_cached_pdf", lambda *args: save_calls.append(args))
    rendered_path = final_pdf_cache.store_final_pdf(
        tmp_path, "key", 5, RenderedPdf(b"%PDF-fresh", 1), {"setting": True}
    )
    assert rendered_path == cached_path
    assert save_calls[0][0:2] == ("key", 5)
    for rendered in (RenderedPdf(b"bad", 1), RenderedPdf(b"%PDF-empty", 0)):
        with pytest.raises(ValueError):
            final_pdf_cache.store_final_pdf(tmp_path, "key", 5, rendered, {})
    with pytest.raises(ValueError, match="completed PDF"):
        final_pdf_cache.export_final_pdf(tmp_path, "key", RenderedPdf(b"bad", 1))

    actual_path = real_write_cached_pdf(tmp_path, "actual", b"%PDF-export")
    assert actual_path.is_file()


def test_font_asset_loading_handles_duplicates_failures_and_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from translate_pdf.text2pdf.utils import font_assets

    directory = tmp_path / "pkg" / "fonts"
    directory.mkdir(parents=True)
    (directory / "good.ttf").write_bytes(b"font")
    (directory / "bad.otf").write_bytes(b"font")
    (directory / "ignored.txt").write_bytes(b"not a font")
    (directory / "sub").mkdir()
    (directory / "sub" / "duplicate.ttf").write_bytes(b"font")

    class FakeFont:
        def __init__(self, filename: str) -> None:
            self.filename = filename

        def getname(self) -> tuple[str, str]:
            return ("Family", "") if "good" in self.filename else ("", "")

    def load_font(filename: str, size: int) -> FakeFont:
        if "bad" in filename:
            raise OSError("broken font")
        return FakeFont(filename)

    monkeypatch.setattr(font_assets.ImageFont, "truetype", load_font)
    monkeypatch.setattr(
        font_assets,
        "__file__",
        str(tmp_path / "pkg" / "a" / "b" / "c" / "d" / "font_assets.py"),
    )
    monkeypatch.setattr(font_assets.sysconfig, "get_path", lambda key: str(directory.parent))
    assets = font_assets.load_font_assets(directory)
    assert len(assets) == 2
    assert assets[0].family == "Family"
    assert assets[1].family == "fonts"
    assert assets[1].style == "Regular"

    monkeypatch.setattr(
        font_assets,
        "__file__",
        str(tmp_path / "isolated" / "a" / "b" / "c" / "d" / "font_assets.py"),
    )
    monkeypatch.setattr(font_assets.sysconfig, "get_path", lambda key: str(tmp_path / "site"))
    assert font_assets.load_font_assets(tmp_path / "missing") == ()
