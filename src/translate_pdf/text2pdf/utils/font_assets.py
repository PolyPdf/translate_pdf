import logging
import sysconfig
from pathlib import Path

from PIL import ImageFont

from ..model.font_asset import FontAsset

logger = logging.getLogger(__name__)


def load_font_assets(fonts_directory: Path) -> tuple[FontAsset, ...]:
    assets: list[FontAsset] = []
    seen_paths: set[Path] = set()
    font_directories = (
        fonts_directory,
        Path(__file__).resolve().parents[4] / "fonts",
        Path(sysconfig.get_path("purelib")) / "fonts",
    )
    for font_directory in font_directories:
        if not font_directory.is_dir():
            continue
        assets.extend(_load_font_directory(font_directory, seen_paths))
    return tuple(assets)


def _load_font_directory(
    font_directory: Path,
    seen_paths: set[Path],
) -> list[FontAsset]:
    assets: list[FontAsset] = []
    for font_path in sorted(font_directory.rglob("*")):
        if not _is_font_file(font_path):
            continue
        resolved_path = font_path.resolve()
        if resolved_path in seen_paths:
            continue
        seen_paths.add(resolved_path)
        asset = _load_font_asset(font_path, font_directory.name)
        if asset is not None:
            assets.append(asset)
    return assets


def _is_font_file(font_path: Path) -> bool:
    return font_path.is_file() and font_path.suffix.casefold() in {".ttf", ".otf"}


def _load_font_asset(font_path: Path, default_family: str) -> FontAsset | None:
    try:
        pillow_font = ImageFont.truetype(font_path.as_posix(), size=1000)
    except OSError:
        logger.warning("Could not load font asset: %s", font_path.name)
        return None
    family_name, style_name = pillow_font.getname()
    return FontAsset(
        family_name or default_family,
        style_name or "Regular",
        font_path,
        pillow_font,
    )
