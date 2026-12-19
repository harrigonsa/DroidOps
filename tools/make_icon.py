"""Genera el icono propio de DroidOps (dibujado con Qt, sin imágenes de terceros).

Uso:  .venv\\Scripts\\python.exe tools\\make_icon.py
Salida: droidops/resources/icons/droidops.ico (16-256 px) y droidops.png (256 px).
"""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "droidops" / "resources" / "icons"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def draw(size: int) -> QImage:
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 256.0

    # Fondo: cuadrado redondeado azul → verde azulado
    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0, QColor("#2f6ce0"))
    gradient.setColorAt(1, QColor("#14a38b"))
    p.setPen(Qt.NoPen)
    p.setBrush(gradient)
    p.drawRoundedRect(QRectF(8 * s, 8 * s, 240 * s, 240 * s), 52 * s, 52 * s)

    # Celular
    p.setBrush(QColor("#ffffff"))
    body = QRectF(74 * s, 40 * s, 108 * s, 176 * s)
    p.drawRoundedRect(body, 20 * s, 20 * s)
    p.setBrush(QColor("#1d2b4f"))
    p.drawRoundedRect(QRectF(86 * s, 62 * s, 84 * s, 128 * s), 8 * s, 8 * s)
    if size >= 32:
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(128 * s, 202 * s), 6 * s, 6 * s)

    # Marca de verificación dentro de la pantalla
    pen = QPen(QColor("#3ee08f"), max(1.5, 16 * s), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    check = QPainterPath(QPointF(104 * s, 128 * s))
    check.lineTo(122 * s, 148 * s)
    check.lineTo(154 * s, 106 * s)
    p.drawPath(check)
    p.end()
    return image


def png_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data)


def write_ico(images: list[tuple[int, bytes]], path: Path) -> None:
    """ICO con entradas PNG (válido desde Windows Vista)."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, blob in images:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset)
        blobs += blob
        offset += len(blob)
    path.write_bytes(header + entries + blobs)


def main() -> int:
    app = QGuiApplication(sys.argv[:1])  # noqa: F841 - necesaria para QPainter
    OUT.mkdir(parents=True, exist_ok=True)
    images = [(size, png_bytes(draw(size))) for size in SIZES]
    write_ico(images, OUT / "droidops.ico")
    (OUT / "droidops.png").write_bytes(images[-1][1])
    print(f"Icono: {OUT / 'droidops.ico'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
