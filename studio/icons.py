"""Small vector icons for normal and HiDPI screens."""

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


ART = Path(__file__).resolve().parents[1] / "web/art.png"
MARK = Path(__file__).with_name("mark.svg")
INK = "#52617B"
VIOLET = "#6853DD"
PATHS = {
    "library": "M3 4h7v7H3z M14 4h7v7h-7z M3 15h7v6H3z M14 15h7v6h-7z",
    "folder": "M3 18V6a2 2 0 012-2h5l2 3h7a2 2 0 012 2v9a2 2 0 01-2 2H5a2 2 0 01-2-2z M3 10h18",
    "scan": "M3 8V5a2 2 0 012-2h3 M16 3h3a2 2 0 012 2v3 M21 16v3a2 2 0 01-2 2h-3 M8 21H5a2 2 0 01-2-2v-3 M3 12h18 M8 8h8 M8 16h8",
    "add": "M12 5v14 M5 12h14",
    "search": "M16.5 10a6.5 6.5 0 11-13 0 6.5 6.5 0 0113 0z M15 15l6 6",
    "translate": "M2 5h12 M8 2v3 M12 5C11 11 8 14 3 16 M5 9c1 3 4 5 7 6 M12 21l5-12 5 12 M14 17h6",
    "book": "M12 7Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 2v13",
    "plug": "M9 3v5 M15 3v5 M6 8h12v3a6 6 0 01-12 0z M12 17v4",
    "tune": "M3 7h4 M12 7h9 M3 17h9 M17 17h4 M12 7a2.5 2.5 0 11-5 0 2.5 2.5 0 015 0z M17 17a2.5 2.5 0 11-5 0 2.5 2.5 0 015 0z",
    "model": "M4 5h16v6H4z M4 15h16v5H4z M8 8h.1 M8 17.5h.1",
    "history": "M3 11a9 9 0 119 10c-3 0-5.4-1.2-7.1-3.3 M3 5v6h6 M12 7v5l3.5 2",
    "unity": "M12 2l9 5v10l-9 5-9-5V7z M3 7l9 5 9-5 M12 12v10 M7.5 4.5l9 5",
    "rpg": "M12 2l10 10-10 10L2 12z M7 7l5 5 5-5 M12 12v8 M4 12h3 M17 12h3",
    "pin": "M9 3h6l-.5 6 3.5 4v2H6v-2l3.5-4z M12 15v6",
    "arrow": "M4 12h15 M13 6l6 6-6 6",
    "right": "M9 5l7 7-7 7",
    "back": "M15 5l-7 7 7 7",
    "down": "M5 9l7 7 7-7",
    "more": "M5 12h.5 M12 12h.5 M19 12h.5",
    "ok": "M4 12l5 5L20 6",
    "play": "M6 4l13 8-13 8Z",
    "stop": "M5 5h14v14H5z",
    "save": "M4 3h13l4 4v14H3V3z M8 3v6h8V3 M7 21v-7h10v7",
    "refresh": "M20 11a8 8 0 10-2 7 M20 5v6h-6",
    "download": "M12 3v12 M7 10l5 5 5-5 M4 14v6h16v-6",
    "upload": "M12 15V3 M7 8l5-5 5 5 M4 14v6h16v-6",
    "undo": "M4 10h10a6 6 0 010 12h-3 M10 4l-6 6 6 6",
    "edit": "M4 15L16 3l5 5L9 20H4z M13 6l5 5",
    "file": "M5 3h9l5 5v13H5z M14 3v5h5 M9 13h6 M9 17h4",
    "copy": "M8 8h12v13H8z M4 16V3h12",
    "spark": "M11 4C10 10 8 12 2 13Q10 14 11 22Q12 14 20 13Q12 12 11 4Z M19 2v6 M16 5h6",
    "bolt": "M14 2L5 13h6l-1 9 9-12h-6z",
    "shield": "M12 3l8 3v6q-1 7-8 10-7-3-8-10V6z M8 12l3 3 5-6",
    "close": "M6 6l12 12 M18 6L6 18",
    "check": "M21 12a9 9 0 11-18 0 9 9 0 0118 0z M8 12l3 3 5-6",
    "alert": "M12 3L2 20h20z M12 9v4 M12 16.5v.3",
    "link": "M9 8l3-3a5 5 0 117 7l-3 3 M15 16l-3 3a5 5 0 11-7-7l3-3 M8 16l8-8",
    "lock": "M5 10h14v11H5z M8 10V7a4 4 0 118 0v3 M12 14v3",
    "help": "M21 12a9 9 0 11-18 0 9 9 0 0118 0z M9 9a3 3 0 115 2l-2 2v1 M12 17h.1",
    "trash": "M4 6h16 M6 6l1 15h10l1-15 M9 6V3h6v3 M10 10v7 M14 10v7",
    "disk": "M4 6a8 3 0 1016 0 8 3 0 10-16 0v12a8 3 0 0016 0V6 M4 12a8 3 0 0016 0",
}


@lru_cache(maxsize=180)
def icon(name, color=INK, gutter=False):
    data = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path d="{PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    renderer = QSvgRenderer(data.encode())
    pm = QPixmap(80 if gutter else 64, 64)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    renderer.render(painter, QRectF(0, 0, 64, 64))
    painter.end()
    return QIcon(pm)
