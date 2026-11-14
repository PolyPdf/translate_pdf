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
        for font_path in sorted(font_directory.rglob("*")):
            if (
                not font_path.is_file()
                or font_path.suffix.casefold() not in {".ttf", ".otf"}
            ):
                continue
            resolved_path = font_path.resolve()
            if resolved_path in seen_paths:
                continue
            seen_paths.add(resolved_path)
            try:
                pillow_font = ImageFont.truetype(font_path.as_posix(), size=1000)
            except OSError:
                logger.warning("Could not load font asset: %s", font_path.name)
                continue
            family_name, style_name = pillow_font.getname()
            family = family_name or font_directory.name
            style = style_name or "Regular"
            assets.append(FontAsset(family, style, font_path, pillow_font))
    return tuple(assets)
