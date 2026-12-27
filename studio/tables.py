"""Virtualized result lists. GUI memory scales with row data, not with widget count."""

from datetime import datetime

from PySide6.QtCore import Qt, QAbstractTableModel, QModelIndex, QRect, QRectF, Signal
from PySide6.QtGui import QColor, QPainter, QFont
from PySide6.QtWidgets import QStyledItemDelegate, QStyle

from .icons import icon, VIOLET

GOOD = ("#067864", "#e0f7ee")
ACCENT = ("#6546cc", "#ede9ff")
WAITING = ("#55647e", "#edf1f7")
WARN = ("#a46517", "#fff2d9")
ERROR = ("#b53249", "#ffeaed")
TEAL = ("#117b95", "#e2f5fb")


def theme(name):
    if name in ("已完成", "已译完", "已翻译", "已校完", "已校对", "已接入", "成功", "已保存", "新增", "已写入"):
        return GOOD
    if name in ("翻译中", "校对中", "已配置", "已修改", "锁定", "保留原文", "进行中", "已调整", "建议锁定"):
        return ACCENT
    if name in ("待复核", "待校对", "已暂停", "已停止", "提醒", "待补译名", "多个建议", "已有记录", "需校对"):
        return WARN
    if name in ("失败", "需修正", "未保存"):
        return ERROR
    return WAITING


def when(stamp):
    if not stamp:
        return "尚未打开"
    date = datetime.fromtimestamp(stamp / 1000)
    return date.strftime("%H:%M") if date.date() == datetime.now().date() else date.strftime("%m/%d %H:%M")


def engine(card):
    family, value = card["family"], card["engine"]
    if family == "unity":
        return "Unity" if value == "Unity" else "Unity · " + value
    return value if value == "MTool" else "RPG · " + value.replace("RPG Maker ", "")


class RowsModel(QAbstractTableModel):
    def __init__(self, columns, cells):
        super().__init__()
        self.columns, self.cells, self.items = columns, cells, []

    def reset(self, items):
        self.beginResetModel()
        self.items = list(items)
        self.endResetModel()

    def notify(self, first=0, last=None):
        if self.items:
            self.dataChanged.emit(
                self.index(first, 0),
                self.index(len(self.items) - 1 if last is None else last, len(self.columns) - 1),
            )

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, direction, role=Qt.DisplayRole):
        if direction == Qt.Horizontal and role == Qt.DisplayRole:
            return self.columns[section]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.items):
            return None
        if role in (Qt.DisplayRole, Qt.ToolTipRole, Qt.AccessibleTextRole):
            text = str(self.cells(self.items[index.row()])[index.column()] or "")
            if role == Qt.ToolTipRole:
                # Plain text only, including strings that look like HTML.
                return "\u2060" + text[:512].replace("<", "‹")
            return text.replace("\n", " ↵ ").replace("\r", "")
        return None


class ReviewRows(RowsModel):
    """Track decisions by original text, so filtering does not change the selection."""

    selectionChanged = Signal()

    def __init__(self):
        super().__init__(["选择", "原文", "现有译文", "拟采用译文"], lambda item: ("", *item))
        self.selected = set()
        self.allowed = set()

    def flags(self, index):
        result = super().flags(index)
        if index.isValid() and index.column() == 0 and self.items[index.row()][0] in self.allowed:
            result |= Qt.ItemIsUserCheckable
        return result

    def data(self, index, role=Qt.DisplayRole):
        if role == Qt.CheckStateRole and index.isValid() and index.column() == 0:
            source = self.items[index.row()][0]
            if source in self.allowed:
                return Qt.Checked if source in self.selected else Qt.Unchecked
        return super().data(index, role)

    def setData(self, index, value, role=Qt.EditRole):
        if not index.isValid() or role != Qt.CheckStateRole or index.column() != 0:
            return False
        key = self.items[index.row()][0]
        if key not in self.allowed:
            return False
        if value in (Qt.Checked, Qt.Checked.value):
            self.selected.add(key)
        else:
            self.selected.discard(key)
        self.dataChanged.emit(index, index, [Qt.CheckStateRole])
        self.selectionChanged.emit()
        return True


class Delegate(QStyledItemDelegate):
    def __init__(self, view, *, badges=(), secondary=(), library=False):
        super().__init__(view)
        self.badges, self.secondary, self.library = badges, secondary, library
        view.setItemDelegate(self)
        view._paint_delegate = self

    @staticmethod
    def draw(painter, rect, text, color, size=13, weight=QFont.Normal, align=Qt.AlignLeft):
        font = painter.font()
        font.setPixelSize(size)
        font.setWeight(weight)
        painter.setFont(font)
        painter.setPen(QColor(color))
        painter.drawText(
            rect,
            align | Qt.AlignVCenter,
            painter.fontMetrics().elidedText(text, Qt.ElideRight, max(0, rect.width())),
        )

    def paint(self, p, opt, index):
        if index.column() == 0 and isinstance(index.model(), ReviewRows):
            super().paint(p, opt, index)
            return
        p.save()
        p.setClipRect(opt.rect)
        p.setRenderHint(QPainter.Antialiasing)
        rect, column = opt.rect, index.column()
        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        selected = bool(opt.state & QStyle.State_Selected)
        hover = bool(opt.state & QStyle.State_MouseOver)
        p.fillRect(rect, QColor("#efeeff" if selected else "#f8f9fc" if hover else "#ffffff"))
        p.fillRect(x, y + h - 1, w, 1, QColor("#eceff5"))
        if selected and column == 0:
            p.fillRect(x, y, 3, h, QColor(VIOLET))
        value = index.data() or ""
        small = column in self.secondary
        if self.library and column == 0:
            card = index.model().items[index.row()]
            color, background = ACCENT if card["family"] == "unity" else TEAL
            pos = QRect(x + 13, y + (h - 36) // 2, 36, 36)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(background if not selected else "#ffffff"))
            p.drawRoundedRect(QRectF(pos), 9, 9)
            icon(card["family"], color).paint(p, pos.adjusted(8, 8, -8, -8))
            left = x + 61
            if card["pinned"]:
                icon("pin", VIOLET).paint(p, QRect(left, y + h // 2 - 17, 14, 14))
                left += 17
            self.draw(
                p,
                QRect(left, y + h // 2 - 22, x + w - left - 7, 23),
                card["name"],
                "#202844",
                14,
                QFont.DemiBold,
            )
            self.draw(p, QRect(x + 61, y + h // 2 + 1, w - 68, 20), value, "#77839a", 11)
        elif column in self.badges:
            color, bg = theme(value)
            font = p.font()
            font.setPixelSize(12)
            font.setWeight(QFont.Medium)
            p.setFont(font)
            width = min(w - 10, p.fontMetrics().horizontalAdvance(value) + 16)
            pill = QRect(x + 8, y + (h - 24) // 2, width, 24)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(bg))
            p.drawRoundedRect(QRectF(pill), 6, 6)
            self.draw(p, pill, value, color, 12, QFont.Medium, Qt.AlignCenter)
        elif self.library and column == 2:
            card = index.model().items[index.row()]
            total, done = card["total"], card["done"]
            if total:
                self.draw(p, QRect(x + 11, y + h // 2 - 17, w - 20, 20), value, "#515f76", 12)
                meter = QRectF(x + 11, y + h // 2 + 8, w - 26, 5)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#dfe4f0"))
                p.drawRoundedRect(meter, 2.5, 2.5)
                if done:
                    meter.setWidth(meter.width() * done / total)
                    p.setBrush(QColor(VIOLET if done < total else "#26ab93"))
                    p.drawRoundedRect(meter, 2.5, 2.5)
            else:
                self.draw(p, rect.adjusted(11, 0, -5, 0), value, "#8893a9", 12)
        else:
            self.draw(
                p, rect.adjusted(11, 0, -8, 0), value, "#7a86a1" if small else "#293450", 12 if small else 13
            )
        p.restore()
