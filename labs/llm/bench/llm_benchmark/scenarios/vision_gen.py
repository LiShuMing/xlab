"""Pure-stdlib deterministic PNG generator for reproducible VLM multimodal benchmarks.

Generates crisp, high-contrast RGB PNGs (quadrants, shapes, bar charts, digit grids,
spatial anomaly grids) with mathematically exact ground truth and zero external image
dependencies.
"""

from __future__ import annotations

import base64
import hashlib
import struct
import zlib
from collections.abc import Mapping, Sequence

RGB = tuple[int, int, int]

COLORS: dict[str, RGB] = {
    "white": (255, 255, 255),
    "black": (20, 20, 24),
    "gray": (210, 214, 220),
    "red": (220, 38, 38),
    "green": (22, 163, 74),
    "blue": (37, 99, 235),
    "yellow": (234, 179, 8),
    "orange": (234, 88, 12),
    "purple": (147, 51, 234),
}

# Crisp 5x7 bitmap glyphs for digits, labels, and chart annotations.
_GLYPHS_5X7: dict[str, tuple[str, ...]] = {
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("01110", "10000", "11110", "10001", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ":": ("00000", "00100", "00100", "00000", "00100", "00100", "00000"),
}


class Canvas:
    """Minimal RGB pixel buffer with crisp rectangle, line, and bitmap-text drawing."""

    def __init__(self, width: int, height: int, bg: RGB = COLORS["white"]) -> None:
        self.width = width
        self.height = height
        r, g, b = bg
        self._buf = bytearray([r, g, b] * (width * height))

    def set_pixel(self, x: int, y: int, color: RGB) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            idx = (y * self.width + x) * 3
            self._buf[idx : idx + 3] = bytes(color)

    def fill_rect(self, x0: int, y0: int, x1: int, y1: int, color: RGB) -> None:
        cx0 = max(0, x0)
        cy0 = max(0, y0)
        cx1 = min(self.width, x1)
        cy1 = min(self.height, y1)
        if cx0 >= cx1 or cy0 >= cy1:
            return
        row_bytes = bytes(color) * (cx1 - cx0)
        for y in range(cy0, cy1):
            start = (y * self.width + cx0) * 3
            self._buf[start : start + len(row_bytes)] = row_bytes

    def stroke_rect(
        self, x0: int, y0: int, x1: int, y1: int, color: RGB, thickness: int = 2
    ) -> None:
        self.fill_rect(x0, y0, x1, y0 + thickness, color)
        self.fill_rect(x0, y1 - thickness, x1, y1, color)
        self.fill_rect(x0, y0, x0 + thickness, y1, color)
        self.fill_rect(x1 - thickness, y0, x1, y1, color)

    def fill_circle(self, cx: int, cy: int, radius: int, color: RGB) -> None:
        r2 = radius * radius
        for y in range(max(0, cy - radius), min(self.height, cy + radius + 1)):
            dy2 = (y - cy) * (y - cy)
            for x in range(max(0, cx - radius), min(self.width, cx + radius + 1)):
                if (x - cx) * (x - cx) + dy2 <= r2:
                    self.set_pixel(x, y, color)

    def draw_line(self, x0: int, y0: int, x1: int, y1: int, color: RGB, thickness: int = 3) -> None:
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        half = max(0, thickness // 2)
        for i in range(steps + 1):
            x = round(x0 + (x1 - x0) * i / steps)
            y = round(y0 + (y1 - y0) * i / steps)
            self.fill_rect(x - half, y - half, x + half + 1, y + half + 1, color)

    def draw_text(
        self, x: int, y: int, text: str, color: RGB = COLORS["black"], scale: int = 3
    ) -> None:
        cursor = x
        for ch in text.upper():
            glyph = _GLYPHS_5X7.get(ch)
            if glyph is not None:
                for gy, row in enumerate(glyph):
                    for gx, bit in enumerate(row):
                        if bit == "1":
                            self.fill_rect(
                                cursor + gx * scale,
                                y + gy * scale,
                                cursor + (gx + 1) * scale,
                                y + (gy + 1) * scale,
                                color,
                            )
            cursor += 6 * scale

    def to_png(self) -> bytes:
        """Encode buffer into a valid 8-bit RGB PNG."""

        def _chunk(tag: bytes, data: bytes) -> bytes:
            return (
                struct.pack(">I", len(data))
                + tag
                + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
            )

        stride = self.width * 3
        raw_rows = bytearray()
        for y in range(self.height):
            raw_rows.append(0)  # Filter type 0 (None)
            start = y * stride
            raw_rows.extend(self._buf[start : start + stride])
        ihdr = struct.pack(">IIBBBBB", self.width, self.height, 8, 2, 0, 0, 0)
        idat = zlib.compress(bytes(raw_rows), level=6)
        return (
            b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", idat)
            + _chunk(b"IEND", b"")
        )


def png_to_data_uri(png_bytes: bytes) -> str:
    """Encode PNG bytes into a ``data:image/png;base64,...`` URI."""
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


def png_sha256(png_bytes: bytes) -> str:
    """Compute SHA-256 hex digest of generated image bytes."""
    return hashlib.sha256(png_bytes).hexdigest()


def make_quadrant_color_png(
    top_left: str = "red",
    top_right: str = "green",
    bottom_left: str = "blue",
    bottom_right: str = "yellow",
    *,
    size: int = 240,
) -> bytes:
    """Create a 2x2 high-contrast color quadrant PNG with crisp white dividers."""
    half = size // 2
    canvas = Canvas(size, size, bg=COLORS["white"])
    canvas.fill_rect(8, 8, half - 4, half - 4, COLORS[top_left])
    canvas.fill_rect(half + 4, 8, size - 8, half - 4, COLORS[top_right])
    canvas.fill_rect(8, half + 4, half - 4, size - 8, COLORS[bottom_left])
    canvas.fill_rect(half + 4, half + 4, size - 8, size - 8, COLORS[bottom_right])
    return canvas.to_png()


def make_shape_count_png(
    *,
    red_squares: int = 3,
    blue_bars: int = 2,
) -> bytes:
    """Create a crisp image with ``red_squares`` squares (top row) and ``blue_bars`` bars."""
    canvas = Canvas(360, 220, bg=COLORS["white"])
    for i in range(red_squares):
        x0 = 24 + i * 76
        canvas.fill_rect(x0, 28, x0 + 48, 76, COLORS["red"])
    for j in range(blue_bars):
        x0 = 24 + j * 136
        canvas.fill_rect(x0, 128, x0 + 104, 164, COLORS["blue"])
    return canvas.to_png()


def make_bar_chart_png(bars: Sequence[tuple[str, int, str]]) -> bytes:
    """Create a crisp labeled vertical bar chart on a 0..100 scale.

    ``bars`` is a sequence of ``(label, value_0_to_100, color_name)``.
    """
    width, height = 420, 280
    canvas = Canvas(width, height, bg=COLORS["white"])
    left, right, top, bottom = 76, 396, 28, 228
    plot_h = bottom - top

    # Horizontal gridlines + Y-axis labels at 0, 25, 50, 75, 100.
    for tick in (0, 25, 50, 75, 100):
        y = bottom - int(plot_h * tick / 100)
        canvas.fill_rect(left, y, right, y + 1, COLORS["gray"])
        label = str(tick)
        lx = left - 10 - len(label) * 12
        canvas.draw_text(lx, y - 7, label, COLORS["black"], scale=2)

    # Axes
    canvas.fill_rect(left, top, left + 2, bottom + 2, COLORS["black"])
    canvas.fill_rect(left, bottom, right, bottom + 2, COLORS["black"])

    count = max(1, len(bars))
    slot_w = (right - left - 20) // count
    bar_w = max(24, slot_w - 28)
    for idx, (label, val, color_name) in enumerate(bars):
        clamped = max(0, min(100, val))
        bx0 = left + 16 + idx * slot_w
        bx1 = bx0 + bar_w
        by0 = bottom - int(plot_h * clamped / 100)
        canvas.fill_rect(bx0, by0, bx1, bottom, COLORS[color_name])
        canvas.stroke_rect(bx0, by0, bx1, bottom, COLORS["black"], thickness=1)
        # Value label above bar and category label below X-axis.
        val_str = str(clamped)
        canvas.draw_text(bx0 + 4, max(4, by0 - 18), val_str, COLORS["black"], scale=2)
        canvas.draw_text(bx0 + bar_w // 2 - 8, bottom + 10, label, COLORS["black"], scale=3)

    return canvas.to_png()


def make_digit_matrix_png(matrix: Sequence[Sequence[int]]) -> bytes:
    """Create a crisp high-contrast grid of single-digit integers (for OCR + math VLM test)."""
    rows = len(matrix)
    cols = len(matrix[0]) if rows else 0
    cell = 76
    pad = 20
    canvas = Canvas(pad * 2 + cols * cell, pad * 2 + rows * cell, bg=COLORS["white"])
    for r, row in enumerate(matrix):
        for c, digit in enumerate(row):
            x0 = pad + c * cell
            y0 = pad + r * cell
            canvas.stroke_rect(x0, y0, x0 + cell, y0 + cell, COLORS["black"], thickness=2)
            canvas.draw_text(x0 + 26, y0 + 22, str(digit), COLORS["black"], scale=4)
    return canvas.to_png()


def make_anomaly_grid_png(
    rows: int = 4,
    cols: int = 4,
    anomaly_row: int = 3,
    anomaly_col: int = 2,
) -> bytes:
    """Create a 1-indexed labeled grid of blue tiles with one red anomaly tile."""
    cell = 56
    margin_left = 54
    margin_top = 48
    w = margin_left + cols * cell + 20
    h = margin_top + rows * cell + 20
    canvas = Canvas(w, h, bg=COLORS["white"])
    for c in range(cols):
        canvas.draw_text(margin_left + c * cell + 22, 16, str(c + 1), COLORS["black"], scale=3)
    for r in range(rows):
        canvas.draw_text(16, margin_top + r * cell + 18, str(r + 1), COLORS["black"], scale=3)
        for c in range(cols):
            x0 = margin_left + c * cell + 4
            y0 = margin_top + r * cell + 4
            color = (
                COLORS["red"] if (r + 1 == anomaly_row and c + 1 == anomaly_col) else COLORS["blue"]
            )
            canvas.fill_rect(x0, y0, x0 + cell - 8, y0 + cell - 8, color)
    return canvas.to_png()


def inspect_png_header(png_bytes: bytes) -> dict[str, int | bool]:
    """Validate PNG magic header and return width/height/bit_depth/color_type."""
    if len(png_bytes) < 24 or png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        return {"valid": False, "width": 0, "height": 0, "bit_depth": 0, "color_type": -1}
    length, tag = struct.unpack(">I4s", png_bytes[8:16])
    if tag != b"IHDR" or length < 13:
        return {"valid": False, "width": 0, "height": 0, "bit_depth": 0, "color_type": -1}
    width, height, bit_depth, color_type = struct.unpack(">IIBB", png_bytes[16:26])
    return {
        "valid": width > 0 and height > 0,
        "width": width,
        "height": height,
        "bit_depth": bit_depth,
        "color_type": color_type,
    }


def make_frustum_clipping_occlusion_png() -> bytes:
    """Create a synthetic viewport scene with 1 clipped, 1 occluded, and 1 fully clear object.

    Ground truth:
      - green_rectangle : fully inside viewport, unoccluded
      - blue_square     : partially occluded behind yellow_circle in foreground
      - red_circle      : right half clipped off the right viewport border
    """
    w, h = 420, 280
    canvas = Canvas(w, h, bg=COLORS["white"])
    canvas.stroke_rect(0, 0, w, h, COLORS["black"], thickness=3)
    # 1. Fully clear green rectangle in top-left.
    canvas.fill_rect(40, 34, 150, 96, COLORS["green"])
    # 2. Blue square partially hidden behind foreground yellow circle.
    canvas.fill_rect(145, 145, 225, 225, COLORS["blue"])
    canvas.fill_circle(215, 190, 44, COLORS["yellow"])
    # 3. Red circle cut off by right viewport edge.
    canvas.fill_circle(w - 6, 130, 52, COLORS["red"])
    return canvas.to_png()


def make_dual_series_line_chart_png(
    series_a: Sequence[int],
    series_b: Sequence[int],
) -> bytes:
    """Create a crisp dual-series line chart over X=1..N on a 0..100 scale.

    Blue = Series A, Red = Series B. No numeric text printed on points.
    """
    w, h = 480, 320
    canvas = Canvas(w, h, bg=COLORS["white"])
    left, right, top, bottom = 72, 448, 52, 262
    plot_w = right - left
    plot_h = bottom - top

    # Legend at top: [Blue] A   [Red] B
    canvas.fill_rect(140, 16, 168, 28, COLORS["blue"])
    canvas.draw_text(176, 14, "A", COLORS["black"], scale=2)
    canvas.fill_rect(260, 16, 288, 28, COLORS["red"])
    canvas.draw_text(296, 14, "B", COLORS["black"], scale=2)

    for tick in (0, 20, 40, 60, 80, 100):
        y = bottom - int(plot_h * tick / 100)
        canvas.fill_rect(left, y, right, y + 1, COLORS["gray"])
        lbl = str(tick)
        canvas.draw_text(left - 10 - len(lbl) * 12, y - 7, lbl, COLORS["black"], scale=2)

    canvas.fill_rect(left, top, left + 2, bottom + 2, COLORS["black"])
    canvas.fill_rect(left, bottom, right, bottom + 2, COLORS["black"])

    n = max(len(series_a), len(series_b), 2)
    xs = [left + 20 + int((plot_w - 40) * i / (n - 1)) for i in range(n)]
    for i, x in enumerate(xs, 1):
        canvas.fill_rect(x, bottom, x + 2, bottom + 6, COLORS["black"])
        canvas.draw_text(x - 6, bottom + 12, str(i), COLORS["black"], scale=2)

    def _plot(values: Sequence[int], color: RGB) -> None:
        pts = [
            (xs[i], bottom - int(plot_h * max(0, min(100, v)) / 100)) for i, v in enumerate(values)
        ]
        for i in range(len(pts) - 1):
            canvas.draw_line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], color, thickness=3)
        for px, py in pts:
            canvas.fill_rect(px - 5, py - 5, px + 6, py + 6, color)

    _plot(series_a, COLORS["blue"])
    _plot(series_b, COLORS["red"])
    return canvas.to_png()


def make_stacked_bar_chart_png(
    bars: Sequence[tuple[str, int, int]],
) -> bytes:
    """Create a stacked bar chart (bottom=Blue, top=Orange) with NO value numbers printed."""
    w, h = 460, 300
    canvas = Canvas(w, h, bg=COLORS["white"])
    left, right, top, bottom = 74, 434, 42, 246
    plot_h = bottom - top

    # Top legend: Blue (bottom) / Orange (top)
    canvas.fill_rect(120, 12, 144, 24, COLORS["blue"])
    canvas.draw_text(152, 10, "B", COLORS["black"], scale=2)
    canvas.fill_rect(250, 12, 274, 24, COLORS["orange"])
    canvas.draw_text(282, 10, "O", COLORS["black"], scale=2)

    for tick in (0, 20, 40, 60, 80, 100):
        y = bottom - int(plot_h * tick / 100)
        canvas.fill_rect(left, y, right, y + 1, COLORS["gray"])
        lbl = str(tick)
        canvas.draw_text(left - 10 - len(lbl) * 12, y - 7, lbl, COLORS["black"], scale=2)

    canvas.fill_rect(left, top, left + 2, bottom + 2, COLORS["black"])
    canvas.fill_rect(left, bottom, right, bottom + 2, COLORS["black"])

    slot_w = (right - left - 20) // max(1, len(bars))
    bar_w = max(28, slot_w - 28)
    for idx, (label, bottom_val, top_val) in enumerate(bars):
        bx0 = left + 16 + idx * slot_w
        bx1 = bx0 + bar_w
        y_mid = bottom - int(plot_h * max(0, min(100, bottom_val)) / 100)
        y_top = bottom - int(plot_h * max(0, min(100, bottom_val + top_val)) / 100)
        canvas.fill_rect(bx0, y_mid, bx1, bottom, COLORS["blue"])
        canvas.fill_rect(bx0, y_top, bx1, y_mid, COLORS["orange"])
        canvas.stroke_rect(bx0, y_top, bx1, bottom, COLORS["black"], thickness=1)
        canvas.draw_text(bx0 + bar_w // 2 - 8, bottom + 12, label, COLORS["black"], scale=3)
    return canvas.to_png()


def make_labeled_matrix_png(matrix: Sequence[Sequence[int]]) -> bytes:
    """Create a crisp 1-indexed labeled NxM digit matrix (for dense spatial table OCR)."""
    rows = len(matrix)
    cols = len(matrix[0]) if rows else 0
    cell = 58
    m_left, m_top = 48, 44
    canvas = Canvas(m_left + cols * cell + 16, m_top + rows * cell + 16, bg=COLORS["white"])
    for c in range(cols):
        canvas.draw_text(m_left + c * cell + 20, 12, str(c + 1), COLORS["blue"], scale=3)
    for r, row in enumerate(matrix):
        canvas.draw_text(14, m_top + r * cell + 18, str(r + 1), COLORS["blue"], scale=3)
        for c, digit in enumerate(row):
            x0 = m_left + c * cell
            y0 = m_top + r * cell
            canvas.stroke_rect(x0, y0, x0 + cell, y0 + cell, COLORS["black"], thickness=2)
            canvas.draw_text(x0 + 20, y0 + 18, str(digit), COLORS["black"], scale=3)
    return canvas.to_png()


def make_visual_diff_grids_png(
    rows: int,
    cols: int,
    base_colors: Sequence[Sequence[str]],
    changed_cells: Mapping[tuple[int, int], str],
) -> bytes:
    """Create side-by-side BEFORE (left) and AFTER (right) 1-indexed tile grids.

    ``changed_cells`` maps 1-based ``(row, col)`` to the replacement color name in AFTER.
    """
    cell = 44
    m_left = 38
    m_top = 56
    panel_w = m_left + cols * cell + 20
    gap = 40
    total_w = panel_w * 2 + gap
    total_h = m_top + rows * cell + 20
    canvas = Canvas(total_w, total_h, bg=COLORS["white"])

    def _draw_panel(x_off: int, title: str, overrides: Mapping[tuple[int, int], str]) -> None:
        canvas.draw_text(x_off + m_left + 12, 10, title, COLORS["black"], scale=2)
        for c in range(cols):
            canvas.draw_text(
                x_off + m_left + c * cell + 16, 32, str(c + 1), COLORS["black"], scale=2
            )
        for r in range(rows):
            canvas.draw_text(
                x_off + 12, m_top + r * cell + 14, str(r + 1), COLORS["black"], scale=2
            )
            for c in range(cols):
                cname = overrides.get((r + 1, c + 1), base_colors[r][c])
                x0 = x_off + m_left + c * cell + 3
                y0 = m_top + r * cell + 3
                canvas.fill_rect(x0, y0, x0 + cell - 6, y0 + cell - 6, COLORS[cname])

    _draw_panel(0, "BEFORE", {})
    canvas.fill_rect(panel_w + gap // 2 - 1, 8, panel_w + gap // 2 + 1, total_h - 8, COLORS["gray"])
    _draw_panel(panel_w + gap, "AFTER", changed_cells)
    return canvas.to_png()


def make_flamegraph_png(
    frames: Sequence[tuple[int, int, int, str, str]],
) -> bytes:
    """Render a bottom-up CPU flamegraph from ``(level, start_pct, end_pct, label, color)``.

    Level 0 sits at the bottom (root frame); callees stack upward. Bar width encodes
    total inclusive time while uncovered top width encodes self-time.
    """
    w, h = 560, 260
    canvas = Canvas(w, h, bg=COLORS["white"])
    canvas.draw_text(18, 10, "CPU FLAMEGRAPH", COLORS["black"], scale=2)

    left, right = 24, w - 24
    usable_w = right - left
    bottom = h - 36
    row_h = 46

    for level, start_pct, end_pct, label, cname in frames:
        x0 = left + int(usable_w * start_pct / 100)
        x1 = left + int(usable_w * end_pct / 100)
        y1 = bottom - level * row_h
        y0 = y1 - row_h + 4
        bg = COLORS[cname]
        canvas.fill_rect(x0, y0, x1, y1, bg)
        canvas.stroke_rect(x0, y0, x1, y1, COLORS["black"], thickness=2)
        text_color = (
            COLORS["white"] if cname in {"blue", "red", "purple", "green"} else COLORS["black"]
        )
        scale = 2
        text_w = len(label) * 6 * scale
        tx = x0 + max(4, (x1 - x0 - text_w) // 2)
        ty = y0 + (y1 - y0 - 7 * scale) // 2
        canvas.draw_text(tx, ty, label, text_color, scale=scale)

    # Bottom axis percentage ticks 0..100
    for pct in (0, 20, 40, 60, 80, 100):
        tx = left + int(usable_w * pct / 100)
        canvas.fill_rect(tx, bottom, tx + 2, bottom + 6, COLORS["black"])
        lbl = str(pct)
        canvas.draw_text(max(4, tx - len(lbl) * 6), bottom + 10, lbl, COLORS["black"], scale=2)
    return canvas.to_png()


def make_latency_qps_dashboard_png(
    p50: Sequence[int],
    p99: Sequence[int],
    qps: Sequence[int],
) -> bytes:
    """Render a synchronized two-panel Latency (P50/P99) + QPS dashboard over windows T1..TN."""
    w, h = 520, 380
    canvas = Canvas(w, h, bg=COLORS["white"])
    left, right = 74, 492
    plot_w = right - left
    n = max(len(p50), len(p99), len(qps), 2)
    xs = [left + 26 + int((plot_w - 52) * i / (n - 1)) for i in range(n)]

    # Top panel: Latency (Blue=P50, Red=P99)
    top1, bot1 = 44, 174
    h1 = bot1 - top1
    canvas.draw_text(left, 14, "LATENCY", COLORS["black"], scale=2)
    canvas.fill_rect(230, 16, 254, 28, COLORS["red"])
    canvas.draw_text(260, 14, "P99", COLORS["black"], scale=2)
    canvas.fill_rect(340, 16, 364, 28, COLORS["blue"])
    canvas.draw_text(370, 14, "P50", COLORS["black"], scale=2)

    for tick in (0, 50, 100):
        y = bot1 - int(h1 * tick / 100)
        canvas.fill_rect(left, y, right, y + 1, COLORS["gray"])
        lbl = str(tick)
        canvas.draw_text(left - 8 - len(lbl) * 12, y - 7, lbl, COLORS["black"], scale=2)
    canvas.fill_rect(left, top1, left + 2, bot1 + 2, COLORS["black"])
    canvas.fill_rect(left, bot1, right, bot1 + 2, COLORS["black"])

    def _line(vals: Sequence[int], color: RGB) -> None:
        pts = [(xs[i], bot1 - int(h1 * max(0, min(100, v)) / 100)) for i, v in enumerate(vals)]
        for i in range(len(pts) - 1):
            canvas.draw_line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], color, thickness=3)
        for px, py in pts:
            canvas.fill_rect(px - 4, py - 4, px + 5, py + 5, color)

    _line(p50, COLORS["blue"])
    _line(p99, COLORS["red"])

    # Bottom panel: QPS bars (Green)
    top2, bot2 = 224, 332
    h2 = bot2 - top2
    canvas.draw_text(left, 196, "QPS", COLORS["black"], scale=2)
    for tick in (0, 50, 100):
        y = bot2 - int(h2 * tick / 100)
        canvas.fill_rect(left, y, right, y + 1, COLORS["gray"])
        lbl = str(tick)
        canvas.draw_text(left - 8 - len(lbl) * 12, y - 7, lbl, COLORS["black"], scale=2)
    canvas.fill_rect(left, top2, left + 2, bot2 + 2, COLORS["black"])
    canvas.fill_rect(left, bot2, right, bot2 + 2, COLORS["black"])

    bar_half = 16
    for i, val in enumerate(qps):
        cx = xs[i]
        by = bot2 - int(h2 * max(0, min(100, val)) / 100)
        canvas.fill_rect(cx - bar_half, by, cx + bar_half, bot2, COLORS["green"])
        canvas.stroke_rect(cx - bar_half, by, cx + bar_half, bot2, COLORS["black"], thickness=1)
        canvas.draw_text(cx - 12, bot2 + 12, f"T{i + 1}", COLORS["black"], scale=2)

    return canvas.to_png()


def make_dense_flamegraph_png(
    frames: Sequence[tuple[int, int, int, str, str]],
) -> bytes:
    """Render a high-density 6+ level bottom-up flamegraph with adaptive label scaling."""
    max_level = max((int(f[0]) for f in frames), default=0)
    row_h = 44
    w = 840
    h = max(320, 74 + (max_level + 1) * row_h)
    canvas = Canvas(w, h, bg=COLORS["white"])
    canvas.draw_text(22, 10, "DENSE CPU FLAMEGRAPH", COLORS["black"], scale=2)

    left, right = 28, w - 28
    usable_w = right - left
    bottom = h - 38

    for level, start_pct, end_pct, label, cname in frames:
        x0 = left + int(usable_w * start_pct / 100)
        x1 = left + int(usable_w * end_pct / 100)
        y1 = bottom - level * row_h
        y0 = y1 - row_h + 4
        bg = COLORS[cname]
        canvas.fill_rect(x0, y0, x1, y1, bg)
        canvas.stroke_rect(x0, y0, x1, y1, COLORS["black"], thickness=2)
        text_color = (
            COLORS["white"]
            if cname in {"blue", "red", "purple", "green", "orange"}
            else COLORS["black"]
        )
        bar_w = x1 - x0
        scale = 2 if (len(label) * 12 + 8) <= bar_w else 1
        text_w = len(label) * 6 * scale
        tx = x0 + max(3, (bar_w - text_w) // 2)
        ty = y0 + (y1 - y0 - 7 * scale) // 2
        canvas.draw_text(tx, ty, label, text_color, scale=scale)

    for pct in (0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100):
        tx = left + int(usable_w * pct / 100)
        canvas.fill_rect(tx, bottom, tx + 2, bottom + 6, COLORS["black"])
        lbl = str(pct)
        canvas.draw_text(max(4, tx - len(lbl) * 6), bottom + 10, lbl, COLORS["black"], scale=2)
    return canvas.to_png()


def make_dense_color_letter_matrix_png(
    color_grid: Sequence[Sequence[str]],
    letter_grid: Sequence[Sequence[str]],
) -> bytes:
    """Render an R×C colored cell matrix with 0-indexed headers and bold letters per tile."""
    rows = len(color_grid)
    cols = len(color_grid[0]) if rows else 0
    cell = 52
    m_left = 46
    m_top = 48
    w = m_left + cols * cell + 20
    h = m_top + rows * cell + 20
    canvas = Canvas(w, h, bg=COLORS["white"])
    canvas.draw_text(m_left, 6, "MATRIX 0-INDEXED", COLORS["black"], scale=2)

    for c in range(cols):
        canvas.draw_text(m_left + c * cell + 20, 26, str(c), COLORS["black"], scale=2)
    for r in range(rows):
        canvas.draw_text(14, m_top + r * cell + 18, str(r), COLORS["black"], scale=2)
        for c in range(cols):
            cname = color_grid[r][c]
            letter = str(letter_grid[r][c]).upper()
            x0 = m_left + c * cell + 3
            y0 = m_top + r * cell + 3
            x1 = x0 + cell - 6
            y1 = y0 + cell - 6
            canvas.fill_rect(x0, y0, x1, y1, COLORS[cname])
            canvas.stroke_rect(x0, y0, x1, y1, COLORS["black"], thickness=1)
            fg = (
                COLORS["white"]
                if cname in {"blue", "red", "purple", "green", "orange"}
                else COLORS["black"]
            )
            canvas.draw_text(x0 + 17, y0 + 16, letter, fg, scale=2)
    return canvas.to_png()


def make_telemetry_panel_png(
    title: str,
    values: Sequence[int],
    color_name: str = "blue",
    *,
    threshold: int | None = None,
) -> bytes:
    """Render a crisp single-metric telemetry panel (T0..TN) for multi-image correlation."""
    w, h = 540, 230
    canvas = Canvas(w, h, bg=COLORS["white"])
    left, right = 68, 512
    top, bot = 44, 184
    plot_w = right - left
    plot_h = bot - top

    canvas.draw_text(left, 12, title.upper(), COLORS["black"], scale=2)
    for tick in (0, 50, 100):
        y = bot - int(plot_h * tick / 100)
        canvas.fill_rect(left, y, right, y + 1, COLORS["gray"])
        lbl = str(tick)
        canvas.draw_text(left - 8 - len(lbl) * 12, y - 7, lbl, COLORS["black"], scale=2)

    if threshold is not None:
        ty = bot - int(plot_h * max(0, min(100, threshold)) / 100)
        for seg_x in range(left, right, 16):
            canvas.fill_rect(seg_x, ty, min(right, seg_x + 9), ty + 2, COLORS["orange"])

    canvas.fill_rect(left, top, left + 2, bot + 2, COLORS["black"])
    canvas.fill_rect(left, bot, right, bot + 2, COLORS["black"])

    n = max(len(values), 2)
    xs = [left + 22 + int((plot_w - 44) * i / (n - 1)) for i in range(n)]
    pts = [
        (xs[i], bot - int(plot_h * max(0, min(100, int(v))) / 100)) for i, v in enumerate(values)
    ]
    col = COLORS[color_name]
    for i in range(len(pts) - 1):
        canvas.draw_line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], col, thickness=3)
    for i, (px, py) in enumerate(pts):
        canvas.fill_rect(px - 5, py - 5, px + 6, py + 6, col)
        canvas.draw_text(px - 12, bot + 12, f"T{i}", COLORS["black"], scale=2)
    return canvas.to_png()


def make_version_tile_grid_png(
    title: str,
    grid_colors: Sequence[Sequence[str]],
) -> bytes:
    """Render a single release health tile grid (0-indexed rows/cols) for multi-image diffing."""
    rows = len(grid_colors)
    cols = len(grid_colors[0]) if rows else 0
    cell = 50
    m_left = 44
    m_top = 60
    w = m_left + cols * cell + 24
    h = m_top + rows * cell + 20
    canvas = Canvas(w, h, bg=COLORS["white"])
    canvas.draw_text(m_left, 10, title.upper(), COLORS["black"], scale=2)
    for c in range(cols):
        canvas.draw_text(m_left + c * cell + 18, 36, str(c), COLORS["black"], scale=2)
    for r in range(rows):
        canvas.draw_text(14, m_top + r * cell + 17, str(r), COLORS["black"], scale=2)
        for c in range(cols):
            cname = grid_colors[r][c]
            x0 = m_left + c * cell + 4
            y0 = m_top + r * cell + 4
            canvas.fill_rect(x0, y0, x0 + cell - 8, y0 + cell - 8, COLORS[cname])
            canvas.stroke_rect(x0, y0, x0 + cell - 8, y0 + cell - 8, COLORS["black"], thickness=1)
    return canvas.to_png()
