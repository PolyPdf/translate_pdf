import pymupdf


def sample_background_color(page: pymupdf.Page, rect: pymupdf.Rect) -> str:
    clipped = rect & page.rect
    if clipped.is_empty:
        return "#ffffff"
    pixmap = page.get_pixmap(
        clip=clipped,
        dpi=72,
        colorspace=pymupdf.csRGB,
        alpha=False,
        annots=False,
    )
    if pixmap.width == 0 or pixmap.height == 0:
        return "#ffffff"
    band_x = max(1, pixmap.width // 10)
    band_y = max(1, pixmap.height // 10)
    pixels = pixmap.samples
    border: list[tuple[int, int, int]] = []
    for y in range(pixmap.height):
        for x in range(pixmap.width):
            if (
                x >= band_x
                and x < pixmap.width - band_x
                and y >= band_y
                and y < pixmap.height - band_y
            ):
                continue
            offset = y * pixmap.stride + x * 3
            border.append((pixels[offset], pixels[offset + 1], pixels[offset + 2]))
    values = tuple(
        sorted(pixel[channel] for pixel in border)[len(border) // 2]
        for channel in range(3)
    )
    return "#" + "".join(f"{value:02x}" for value in values)
