"""Visual primitives used by every workspace."""

from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QRectF, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap, QLinearGradient, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStyledItemDelegate,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, VERSION
from .icons import ART, INK, MARK, VIOLET, icon

STRETCH = QHeaderView.Stretch
HORIZONTAL = Qt.Horizontal


def style(app):
    app.setStyle("Fusion")
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setOrganizationName("SakuraRPGTools")
    app.setWindowIcon(QIcon(str(MARK)))
    app.setFont(QFont("Microsoft YaHei UI", 10))
    palette = app.style().standardPalette()
    for role, color in (
        (QPalette.Window, "#f5f6fa"),
        (QPalette.WindowText, "#16223b"),
        (QPalette.Base, "#ffffff"),
        (QPalette.Text, "#1b2541"),
        (QPalette.Button, "#fff"),
        (QPalette.ButtonText, "#283450"),
        (QPalette.Highlight, VIOLET),
        (QPalette.HighlightedText, "#fff"),
        (QPalette.PlaceholderText, "#8b96aa"),
    ):
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    base = Path(__file__).resolve().parent
    qss = (base / "theme.qss").read_text(encoding="utf-8")
    for name in ("arrow", "check", "up"):
        qss = qss.replace("@" + name.upper() + "@", (base / f"{name}.svg").as_posix())
    app.setStyleSheet(qss)


def named(widget, kind):
    widget.setObjectName(kind)
    return widget


def restyle(widget, kind):
    if widget.objectName() != kind:
        widget.setObjectName(kind)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


def box(owner=None, gap=10, margins=0, *, horizontal=False):
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(owner)
    layout.setSpacing(gap)
    layout.setContentsMargins(*((margins,) * 4 if isinstance(margins, int) else margins))
    return layout


def row(*items, gap=8, margins=0):
    layout = box(gap=gap, margins=margins, horizontal=True)
    for item in items:
        if item is None:
            layout.addStretch(1)
        elif isinstance(item, int):
            layout.addSpacing(item)
        elif isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
    return layout


def grid(gap=14):
    layout = QGridLayout()
    layout.setSpacing(gap)
    layout.setContentsMargins(0, 0, 0, 0)
    return layout


def field(text, control, desc=None):
    group = box(gap=6)
    caption = label(text, "field")
    caption.setBuddy(control)
    group.addWidget(caption)
    group.addWidget(control)
    if desc:
        group.addWidget(label(desc, "hint", wrap=True))
    return group


def panel(margins=18, gap=13, kind="panel", horizontal=False):
    frame = named(QFrame(), kind)
    return frame, box(frame, gap, margins, horizontal=horizontal)


def divider(dark=False):
    line = named(QFrame(), "sideLine" if dark else "separator")
    line.setFixedHeight(1)
    return line


def scroll(content):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setWidget(content)
    return area


def label(text="", kind="", *, wrap=False):
    widget = named(QLabel(), kind)
    widget.setTextFormat(Qt.PlainText)
    widget.setText(text)
    widget.setWordWrap(wrap)
    if wrap:
        widget.setMinimumWidth(20)
        widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return widget


class Elide(QLabel):
    def __init__(self, text="", kind=""):
        super().__init__()
        self.setObjectName(kind)
        self.setTextFormat(Qt.PlainText)
        policy = QSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        policy.setHorizontalStretch(1)
        self.setSizePolicy(policy)
        self.setMinimumWidth(12)
        self.setText(text)

    def setText(self, text):
        super().setText(text)
        self.setToolTip(text)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().windowText().color())
        painter.drawText(
            self.contentsRect(),
            Qt.AlignLeft | Qt.AlignVCenter,
            self.fontMetrics().elidedText(
                self.text().replace("\n", " "), Qt.ElideRight, self.contentsRect().width()
            ),
        )


def image_icon(name, color=INK, size=17):
    image = label()
    image.setFixedSize(size, size)
    image.setPixmap(icon(name, color).pixmap(QSize(size, size), image.devicePixelRatioF()))
    return image


def button(text, glyph=None, kind="", tip="", *, size=16):
    btn = named(QPushButton(text), kind)
    btn.setCursor(Qt.PointingHandCursor)
    if glyph:
        color = {"primary": "#ffffff", "link": VIOLET, "danger": "#b93147", "soft": VIOLET}.get(kind, INK)
        btn.setIcon(icon(glyph, color, gutter=bool(text)))
        btn.setIconSize(QSize(size + size // 4 if text else size, size))
    if not text:
        btn.setFixedWidth(34)
        btn.setAccessibleName(tip)
    if tip:
        btn.setToolTip(tip)
    btn.setAutoDefault(False)
    return btn


def menu_button(title, glyph=None, kind="", tip=""):
    btn = button(title + ("  ▾" if title else ""), glyph, kind, tip)
    menu = QMenu(btn)
    btn.setMenu(menu)
    return btn, menu


def action(menu, text, fn, glyph=None):
    item = menu.addAction(icon(glyph), text) if glyph else menu.addAction(text)
    item.triggered.connect(lambda _=False: fn())
    return item


def edit(placeholder="", *, search=False):
    widget = QLineEdit()
    widget.setAcceptDrops(False)
    widget.setClearButtonEnabled(True)
    widget.setPlaceholderText(placeholder)
    widget.setMinimumWidth(60)
    if search:
        widget.addAction(icon("search", "#8491a9"), QLineEdit.LeadingPosition)
    return widget


def memo(placeholder="", *, height=None, kind=""):
    widget = named(QPlainTextEdit(), kind)
    widget.setPlaceholderText(placeholder)
    widget.setAcceptDrops(False)
    widget.setTabChangesFocus(True)
    widget.setMinimumSize(20, 45)
    if height:
        widget.setFixedHeight(height)
    return widget


def choice(values=()):
    widget = QComboBox()
    widget.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    widget.setMinimumContentsLength(3)
    widget.setItemDelegate(QStyledItemDelegate(widget))
    widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    options(widget, values)
    return widget


def options(widget, values, selected=None):
    with blocked(widget):
        widget.clear()
        items = values.items() if hasattr(values, "items") else ((v, v) for v in values)
        for value, text in items:
            widget.addItem(text, value)
        if selected is not None:
            widget.setCurrentIndex(max(0, widget.findData(selected)))


@contextmanager
def blocked(widget):
    old = widget.blockSignals(True)
    try:
        yield
    finally:
        widget.blockSignals(old)


def spin(lo, hi, value, suffix="", *, decimal=False):
    widget = QDoubleSpinBox() if decimal else QSpinBox()
    if decimal:
        widget.setDecimals(3)
        widget.setSingleStep(0.05)
    widget.setRange(lo, hi)
    widget.setValue(value)
    widget.setSuffix(suffix)
    widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return widget


def meter():
    bar = QProgressBar()
    bar.setTextVisible(False)
    bar.setFixedHeight(6)
    bar.setValue(0)
    return bar


def checkbox(title, checked=False, tip=""):
    widget = QCheckBox(title)
    widget.setChecked(checked)
    widget.setToolTip(tip)
    widget.setCursor(Qt.PointingHandCursor)
    return widget


class Segment(QFrame):
    changed = Signal(str)

    def __init__(self, entries):
        super().__init__()
        self.setObjectName("quiet")
        self.group = QButtonGroup(self)
        self.buttons = {}
        lay = box(self, gap=1, margins=3, horizontal=True)
        for index, (key, text) in enumerate(entries.items()):
            item = button(text, kind="seg")
            self.buttons[key] = item
            item.setCheckable(True)
            self.group.addButton(item, index)
            item.setChecked(index == 0)
            item.clicked.connect(lambda _=False, k=key: self.changed.emit(k))
            lay.addWidget(item)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def select(self, key):
        self.buttons[key].setChecked(True)

    @property
    def value(self):
        return next(k for k, btn in self.buttons.items() if btn.isChecked())


class Table(QTableView):
    enteredRow = Signal()

    def __init__(self, model, height=50):
        super().__init__()
        self.setModel(model)
        self.setFrameShape(QFrame.NoFrame)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setMouseTracking(True)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setMinimumSize(100, 85)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(height)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        header.setFixedHeight(37)
        header.setMinimumSectionSize(30)
        self.doubleClicked.connect(lambda _: self.enteredRow.emit())

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.enteredRow.emit()
        else:
            super().keyPressEvent(event)

    def columns(self, *sizes):
        header = self.horizontalHeader()
        for i, size in enumerate(sizes):
            if size == STRETCH:
                header.setSectionResizeMode(i, STRETCH)
            else:
                header.setSectionResizeMode(i, QHeaderView.Fixed)
                self.setColumnWidth(i, size)


class Artwork(QWidget):
    """The original project's illustration, composed into the sidebar."""

    def __init__(self):
        super().__init__()
        self.pm = QPixmap(str(ART))
        self.setMinimumHeight(0)
        self.setMaximumHeight(206)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def paintEvent(self, event):
        if self.pm.isNull() or not self.height():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        w, h = self.width(), self.height()
        scale = max(w / self.pm.width(), h / self.pm.height())
        width = w / scale
        left = max(0.0, min(self.pm.width() - width, self.pm.width() * 0.66 - width / 2))
        painter.drawPixmap(QRectF(self.rect()), self.pm, QRectF(left, 0.0, width, h / scale))
        shade = QLinearGradient(0, 0, 0, h)
        shade.setColorAt(0.0, QColor("#181c33"))
        shade.setColorAt(0.38, QColor(24, 28, 51, 36))
        shade.setColorAt(1.0, QColor(24, 28, 51, 15))
        painter.fillRect(self.rect(), shade)


class Page(QWidget):
    def __init__(self, app, title, subtitle=""):
        super().__init__()
        self.app = app
        self.setObjectName("page")
        self.body = box(self, gap=15, margins=(23, 17, 23, 16))
        self.heading = label(title, "title")
        self.caption = Elide(subtitle, "hint")
        titleblock = box(gap=4)
        self.title_row = row(self.heading)
        self.title_row.addStretch()
        titleblock.addLayout(self.title_row)
        titleblock.addWidget(self.caption)
        self.toolbar = row()
        top = row(gap=8)
        top.addLayout(titleblock, 1)
        top.addLayout(self.toolbar)
        self.body.addLayout(top)

    def bind(self, widget, fn):
        widget.clicked.connect(lambda _=False: self.app.guard(fn))
        return widget

    def add_button(self, text, fn, glyph=None, kind="", tip=""):
        btn = self.bind(button(text, glyph, kind, tip), fn)
        self.toolbar.addWidget(btn)
        return btn

    def focus_search(self):
        if hasattr(self, "search"):
            self.search.setFocus()
            self.search.selectAll()
