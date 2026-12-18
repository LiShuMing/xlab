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
from collections.abc import Sequence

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

# Crisp 5x7 bitmap glyphs for digits 0-9 and uppercase labels A-D.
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
