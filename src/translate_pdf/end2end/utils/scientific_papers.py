import pymupdf


def render_scientific_paper(page: pymupdf.Page, source: str, *, bars: bool) -> None:
    blocks = source.split("\n\n")
    if len(blocks) != 15:
        raise ValueError("Scientific paper fixture needs fifteen content blocks")
    navy, teal = (0.08, 0.16, 0.25), (0.04, 0.43, 0.46)
    page.draw_rect(pymupdf.Rect(0, 0, 595, 30), fill=navy, color=navy)
    _box(page, pymupdf.Rect(42, 9, 560, 29), blocks[0], 8.5, "hebo", (1, 1, 1))
    _box(page, pymupdf.Rect(42, 48, 553, 100), blocks[1], 22, "tibo", navy)
    _box(page, pymupdf.Rect(42, 105, 553, 121), blocks[2], 10, "hebo", navy)
    _box(page, pymupdf.Rect(42, 121, 553, 137), blocks[3], 8.5, "helv", navy)
    notice = pymupdf.Rect(42, 145, 553, 165)
    page.draw_rect(notice, fill=(1, 0.96, 0.82), color=(0.89, 0.76, 0.36), width=0.5)
    _box(page, pymupdf.Rect(48, 150, 547, 164), blocks[4], 8, "hebo", navy)
    page.draw_line((297, 181), (297, 720), color=(0.84, 0.87, 0.9), width=0.5)
    _section(page, pymupdf.Rect(42, 182, 282, 338), blocks[5], teal)
    _section(page, pymupdf.Rect(42, 349, 282, 495), blocks[6], teal)
    _section(page, pymupdf.Rect(42, 506, 282, 667), blocks[7], teal)
    _flow(page, blocks[8].splitlines(), navy)
    _section(page, pymupdf.Rect(312, 182, 553, 333), blocks[9], teal)
    _box(page, pymupdf.Rect(312, 566, 553, 598), blocks[10], 8, "heit", navy)
    _plot(page, blocks[11].splitlines(), bars=bars)
    _section(page, pymupdf.Rect(312, 604, 553, 737), blocks[12], teal)
    page.draw_line((42, 749), (553, 749), color=navy, width=0.7)
    _box(page, pymupdf.Rect(42, 758, 553, 804), blocks[13], 8, "tiro", navy)
    _box(
        page,
        pymupdf.Rect(42, 819, 553, 837),
        blocks[14],
        7.5,
        "helv",
        (0.35, 0.4, 0.45),
    )


def _box(
    page: pymupdf.Page,
    rect: pymupdf.Rect,
    text: str,
    size: float,
    font: str,
    color: tuple[float, float, float],
) -> None:
    if (
        page.insert_textbox(
            rect, text, fontsize=size, fontname=font, color=color, lineheight=1.2
        )
        < 0
    ):
        raise ValueError("Scientific sample text does not fit its layout")


def _section(
    page: pymupdf.Page, rect: pymupdf.Rect, text: str, color: tuple[float, float, float]
) -> None:
    heading, _, body = text.partition("\n")
    _box(
        page,
        pymupdf.Rect(rect.x0, rect.y0, rect.x1, rect.y0 + 18),
        heading,
        10,
        "hebo",
        color,
    )
    _box(
        page,
        pymupdf.Rect(rect.x0, rect.y0 + 23, rect.x1, rect.y1),
        body,
        9.5,
        "tiro",
        (0.12, 0.15, 0.18),
    )


def _flow(
    page: pymupdf.Page, labels: list[str], color: tuple[float, float, float]
) -> None:
    if len(labels) != 3:
        raise ValueError("Scientific flow diagram needs three labels")
    for index, label in enumerate(labels):
        x = 42 + index * 82
        rect = pymupdf.Rect(x, 690, x + 72, 719)
        page.draw_rect(rect, color=color, fill=(0.92, 0.96, 0.97), width=0.8)
        _box(page, pymupdf.Rect(x + 6, 700, x + 70, 718), label, 7, "hebo", color)
        if index < 2:
            page.draw_line((x + 72, 704), (x + 81, 704), color=color, width=1)


def _plot(page: pymupdf.Page, labels: list[str], *, bars: bool) -> None:
    x, y, width, height = 342.0, 356.0, 200.0, 158.0
    blue, amber = (0.08, 0.42, 0.62), (0.88, 0.48, 0.13)
    _box(page, pymupdf.Rect(312, 337, 553, 353), labels[0], 7.5, "helv", blue)
    for index, label in enumerate(labels[1:6]):
        tick_y = y + height - index * height / 4
        page.draw_line(
            (x, tick_y), (x + width, tick_y), color=(0.87, 0.9, 0.93), width=0.5
        )
        _box(
            page,
            pymupdf.Rect(313, tick_y - 4, 339, tick_y + 10),
            label,
            7,
            "helv",
            (0.3, 0.35, 0.4),
        )
    page.draw_line((x, y), (x, y + height), color=blue, width=0.8)
    page.draw_line((x, y + height), (x + width, y + height), color=blue, width=0.8)
    ticks = labels[6:-3]
    for index, label in enumerate(ticks):
        tick_x = x + (index + 0.5) * width / len(ticks)
        _box(
            page,
            pymupdf.Rect(tick_x - 8, y + height + 4, tick_x + 12, y + height + 16),
            label,
            7,
            "helv",
            blue,
        )
    _box(page, pymupdf.Rect(380, 535, 550, 547), labels[-3], 7.5, "helv", blue)
    values = (
        ((22, 36, 51, 64), (35, 54, 76, 91))
        if bars
        else ((12, 26, 41, 55, 68), (14, 35, 54, 76, 94))
    )
    for series, (data, color) in enumerate(zip(values, (blue, amber), strict=True)):
        points: list[pymupdf.Point] = []
        for index, value in enumerate(data):
            point_x = x + (index + 0.5) * width / len(data)
            point_y = y + height * (1 - value / 100)
            if bars:
                left = point_x - 13 + series * 13
                page.draw_rect(
                    pymupdf.Rect(left, point_y, left + 11, y + height),
                    color=color,
                    fill=color,
                )
            else:
                points.append(pymupdf.Point(point_x, point_y))
                page.draw_circle((point_x, point_y), 2, fill=color, color=color)
        if points:
            page.draw_polyline(points, color=color, width=1.7)
        legend_x = 331 + series * 112
        page.draw_line((legend_x, 555), (legend_x + 12, 555), color=color, width=2)
        _box(
            page,
            pymupdf.Rect(legend_x + 17, 550, legend_x + 105, 565),
            labels[-2 + series],
            7.5,
            "helv",
            color,
        )
