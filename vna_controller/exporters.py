"""Export helpers for measurement data."""

from __future__ import annotations

import csv
from pathlib import Path

from .scpi import MeasurementData


def save_csv(path: str | Path, data: MeasurementData) -> None:
    target = Path(path)
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["frequency_hz", "real", "imag", "magnitude_db", "s_parameter"])
        for frequency, real, imag, magnitude in zip(
            data.frequencies_hz,
            data.real,
            data.imag,
            data.magnitude_db,
        ):
            writer.writerow([frequency, real, imag, magnitude, data.s_parameter])


def save_touchstone(path: str | Path, data: MeasurementData, z0_ohm: float = 50.0) -> None:
    target = Path(path)
    if target.suffix.lower() == ".s1p":
        _save_s1p(target, data, z0_ohm)
    else:
        _save_s2p(target, data, z0_ohm)


def save_plot_ppm(path: str | Path, data: MeasurementData, width: int = 1000, height: int = 640) -> None:
    target = Path(path)
    pixels = [[(255, 255, 255) for _ in range(width)] for _ in range(height)]
    margins = (72, 24, 32, 56)
    left, top, right, bottom = margins
    plot_width = max(width - left - right, 1)
    plot_height = max(height - top - bottom, 1)

    def draw_line(x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int]) -> None:
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        error = dx + dy
        while True:
            if 0 <= x0 < width and 0 <= y0 < height:
                pixels[y0][x0] = color
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * error
            if e2 >= dy:
                error += dy
                x0 += sx
            if e2 <= dx:
                error += dx
                y0 += sy

    for x in range(left, left + plot_width):
        pixels[top + plot_height][x] = (180, 180, 180)
    for y in range(top, top + plot_height + 1):
        pixels[y][left] = (180, 180, 180)

    points = _plot_points(data, left, top, plot_width, plot_height)
    for first, second in zip(points, points[1:]):
        draw_line(first[0], first[1], second[0], second[1], (31, 94, 173))

    with target.open("w", encoding="ascii") as handle:
        handle.write(f"P3\n{width} {height}\n255\n")
        for row in pixels:
            handle.write(" ".join(f"{r} {g} {b}" for r, g, b in row))
            handle.write("\n")


def save_plot_jpg(path: str | Path, data: MeasurementData, width: int = 1600, height: int = 960) -> None:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise RuntimeError("Pillow is required to export JPG images.") from exc

    target = Path(path)
    image = Image.new("RGB", (width, height), (248, 250, 252))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()
    margins = (96, 56, 48, 88)
    left, top, right, bottom = margins
    plot_width = max(width - left - right, 1)
    plot_height = max(height - top - bottom, 1)

    draw.rectangle((left, top, left + plot_width, top + plot_height), outline=(217, 226, 239), width=2)
    for index in range(1, 5):
        x = int(left + (plot_width * index / 5))
        y = int(top + (plot_height * index / 5))
        draw.line((x, top, x, top + plot_height), fill=(237, 242, 247), width=1)
        draw.line((left, y, left + plot_width, y), fill=(237, 242, 247), width=1)

    points = _plot_points(data, left, top, plot_width, plot_height)
    if len(points) > 1:
        draw.line(points, fill=(37, 99, 235), width=4, joint="curve")
    elif points:
        x, y = points[0]
        draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=(37, 99, 235))

    values = data.magnitude_db
    if values and data.frequencies_hz:
        draw.text((left, 20), f"{data.s_parameter} magnitude dB", fill=(23, 32, 51), font=font)
        draw.text((left, height - 48), f"{min(data.frequencies_hz):.6g} Hz", fill=(102, 112, 133), font=font)
        draw.text((left + plot_width - 120, height - 48), f"{max(data.frequencies_hz):.6g} Hz", fill=(102, 112, 133), font=font)
        draw.text((12, top), f"{max(values):.2f}", fill=(102, 112, 133), font=font)
        draw.text((12, top + plot_height - 12), f"{min(values):.2f}", fill=(102, 112, 133), font=font)

    image.save(target, format="JPEG", quality=92, optimize=True)


def _save_s1p(path: Path, data: MeasurementData, z0_ohm: float) -> None:
    with path.open("w", encoding="ascii") as handle:
        handle.write(f"! Exported selected parameter {data.s_parameter}\n")
        handle.write(f"# Hz S RI R {z0_ohm:g}\n")
        for frequency, real, imag in zip(data.frequencies_hz, data.real, data.imag):
            handle.write(f"{frequency:.12g} {real:.12g} {imag:.12g}\n")


def _save_s2p(path: Path, data: MeasurementData, z0_ohm: float) -> None:
    index = {"S11": 0, "S21": 1, "S12": 2, "S22": 3}.get(data.s_parameter.upper(), 1)
    with path.open("w", encoding="ascii") as handle:
        handle.write(f"! Exported selected parameter {data.s_parameter}; other terms are zero-filled.\n")
        handle.write(f"# Hz S RI R {z0_ohm:g}\n")
        for frequency, real, imag in zip(data.frequencies_hz, data.real, data.imag):
            terms = [(0.0, 0.0), (0.0, 0.0), (0.0, 0.0), (0.0, 0.0)]
            terms[index] = (real, imag)
            values = " ".join(f"{re_value:.12g} {im_value:.12g}" for re_value, im_value in terms)
            handle.write(f"{frequency:.12g} {values}\n")


def _plot_points(
    data: MeasurementData,
    left: int,
    top: int,
    plot_width: int,
    plot_height: int,
) -> list[tuple[int, int]]:
    values = data.magnitude_db
    if not data.frequencies_hz or not values:
        return []

    min_frequency = min(data.frequencies_hz)
    max_frequency = max(data.frequencies_hz)
    min_value = min(values)
    max_value = max(values)
    if max_frequency == min_frequency:
        max_frequency = min_frequency + 1.0
    if max_value == min_value:
        max_value = min_value + 1.0

    points: list[tuple[int, int]] = []
    for frequency, value in zip(data.frequencies_hz, values):
        x_ratio = (frequency - min_frequency) / (max_frequency - min_frequency)
        y_ratio = (value - min_value) / (max_value - min_value)
        x = int(left + x_ratio * plot_width)
        y = int(top + (1.0 - y_ratio) * plot_height)
        points.append((x, y))
    return points
