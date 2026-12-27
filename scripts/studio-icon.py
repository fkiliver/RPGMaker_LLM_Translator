"""Render the workbench vector mark at native Windows icon resolutions."""

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

renderer = QSvgRenderer(str(Path(__file__).resolve().parents[1] / "studio/mark.svg"))
if not renderer.isValid():
    raise ValueError("Invalid icon")
sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
header = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
payload = bytearray()
for size in sizes:
    image = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise OSError("Could not render Windows application icon")
    data = bytes(buffer.data())
    header += struct.pack(
        "<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), 6 + len(sizes) * 16 + len(payload)
    )
    payload += data
Path(sys.argv[1]).write_bytes(header + payload)
