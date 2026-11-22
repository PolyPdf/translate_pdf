import importlib
from pathlib import Path


def test_all_source_modules_import() -> None:
    source_root = Path(__file__).resolve().parents[2] / "src" / "translate_pdf"
    module_names = sorted(
        ".".join(path.relative_to(source_root.parent).with_suffix("").parts)
        for path in source_root.rglob("*.py")
    )

    imported_modules = [importlib.import_module(name) for name in module_names]

    assert len(imported_modules) == len(module_names)
