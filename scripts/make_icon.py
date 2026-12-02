"""Disegna l'icona originale del launcher e salva assets\\icon.ico (solo libreria standard).

Vento a pennellate d'oro su fondo inchiostro, con il tricolore in basso. Non usa il logo del gioco.
"""

import struct
import sys
import zlib
from pathlib import Path

SIDE = 768  # tela grande: ogni misura dell'icona ne è un divisore intero
SIZES = (256, 128, 64, 48, 32, 24, 16)
INK = (20, 22, 26, 255)
GOLD = (212, 168, 87, 255)
GREEN = (0, 146, 70, 255)
WHITE = (241, 242, 241, 255)
RED = (206, 43, 55, 255)
CORNER = 150
BAND_TOP = 590

Color = tuple[int, int, int, int]
Point = tuple[float, float]


def _row_limits(y: int) -> tuple[int, int]:
    """Inizio e fine della riga dentro il quadrato con gli angoli arrotondati."""
    center = y + 0.5
    depth = max(CORNER - center, center - (SIDE - CORNER), 0.0)
    inset = CORNER - (CORNER**2 - depth**2) ** 0.5 if depth else 0.0
    return round(inset), SIDE - round(inset)


def _span(canvas: bytearray, y: int, start: int, end: int, color: Color) -> None:
    left, right = _row_limits(y)
    start, end = max(start, left), min(end, right)
    if end > start:
        offset = y * SIDE * 4
        canvas[offset + start * 4 : offset + end * 4] = bytes(color) * (end - start)


def _disc(canvas: bytearray, center: Point, radius: float, color: Color) -> None:
    cx, cy = center
    for y in range(max(int(cy - radius), 0), min(int(cy + radius) + 1, SIDE)):
        half_sq = radius**2 - (y + 0.5 - cy) ** 2
        if half_sq > 0:
            half = half_sq**0.5
            _span(canvas, y, round(cx - half), round(cx + half), color)


def _stroke(canvas: bytearray, points: tuple[Point, Point, Point, Point], widths: tuple[float, float, float]) -> None:
    """Pennellata: curva di Bézier cubica con spessore iniziale, centrale e finale."""
    first, middle, last = widths
    steps = 900
    for step in range(steps + 1):
        t = step / steps
        u = 1 - t
        weights = (u**3, 3 * u * u * t, 3 * u * t * t, t**3)
        x = sum(w * p[0] for w, p in zip(weights, points))
        y = sum(w * p[1] for w, p in zip(weights, points))
        width = first + (middle - first) * t * 2 if t < 0.5 else middle + (last - middle) * (t - 0.5) * 2
        _disc(canvas, (x, y), width / 2, GOLD)


def draw() -> bytearray:
    canvas = bytearray(SIDE * SIDE * 4)
    for y in range(SIDE):
        _span(canvas, y, 0, SIDE, INK)
    # tre folate: ognuna sale in un ricciolo
    _stroke(canvas, ((105, 230), (290, 150), (420, 285), (555, 205)), (14, 56, 50))
    _stroke(canvas, ((555, 205), (650, 140), (555, 60), (495, 130)), (50, 34, 12))
    _stroke(canvas, ((80, 355), (290, 270), (460, 450), (645, 330)), (18, 70, 54))
    _stroke(canvas, ((645, 330), (735, 260), (645, 190), (590, 262)), (54, 36, 12))
    _stroke(canvas, ((150, 495), (300, 430), (390, 540), (515, 475)), (12, 50, 40))
    _stroke(canvas, ((515, 475), (590, 432), (535, 372), (485, 418)), (40, 28, 10))
    third = SIDE // 3
    for y in range(BAND_TOP, SIDE):
        for index, color in enumerate((GREEN, WHITE, RED)):
            _span(canvas, y, index * third, (index + 1) * third, color)
    return canvas


def downsample(canvas: bytearray, size: int) -> bytes:
    """Media dei blocchi, pesata sull'opacità, per bordi morbidi."""
    factor = SIDE // size
    out = bytearray()
    for y in range(size):
        rows = [canvas[(y * factor + dy) * SIDE * 4 : (y * factor + dy + 1) * SIDE * 4] for dy in range(factor)]
        for x in range(size):
            start, end = x * factor * 4, (x + 1) * factor * 4
            alpha = sum(sum(row[start + 3 : end : 4]) for row in rows)
            for channel in range(3):
                total = sum(sum(row[start + channel : end : 4]) for row in rows)  # fuori dalla forma vale 0
                out.append(min(round(total * 255 / alpha), 255) if alpha else 0)
            out.append(round(alpha / factor**2))
    return bytes(out)


def png(pixels: bytes, size: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    raw = b"".join(b"\x00" + pixels[y * size * 4 : (y + 1) * size * 4] for y in range(size))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def ico(images: list[tuple[int, bytes]]) -> bytes:
    offset = 6 + 16 * len(images)
    entries, body = b"", b""
    for size, data in images:
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        body += data
    return struct.pack("<HHH", 0, 1, len(images)) + entries + body


def main() -> None:
    out = Path(__file__).resolve().parent.parent / "assets"
    out.mkdir(exist_ok=True)
    canvas = draw()
    images = [(size, png(downsample(canvas, size), size)) for size in SIZES]
    (out / "icon.ico").write_bytes(ico(images))
    if len(sys.argv) > 1:  # anteprima facoltativa in PNG
        Path(sys.argv[1]).write_bytes(images[0][1])
    print(f"Icona salvata in {out / 'icon.ico'}")


if __name__ == "__main__":
    main()
