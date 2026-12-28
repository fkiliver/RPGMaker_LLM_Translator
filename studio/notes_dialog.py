"""Edit a local copy of the story notes. Only the caller applies the result."""

from pathlib import Path

from desktop.story_notes import validate_notes as unity_notes
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QWidget

from Mtool.game_folder import plain, read_json
from Mtool.story_notes import validate_notes as rpg_notes
from Mtool.task_file import atomic_write

from .documents import json_bytes
from .icons import VIOLET
from .tables import Delegate, ReviewRows, RowsModel
from .widgets import (
    STRETCH,
    Table,
    blocked,
    box,
    button,
    divider,
    edit,
    image_icon,
    label,
    memo,
    panel,
    restyle,
    row,
    scroll,
)

_LIMIT = 256
_FILES = "剧情记忆 (*.json)"


def _window(dialog, title, width, height):
    dialog.setObjectName("canvas")
    dialog.setWindowTitle(title)
    dialog.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
    screen = dialog.screen().availableGeometry()
    dialog.resize(min(width, screen.width() - 40), min(height, screen.height() - 76))
    return box(dialog, gap=12, margins=18)


class _ImportDialog(QDialog):
    """Only new keys start checked. Conflicting notes require individual approval."""

    def __init__(self, parent, current, incoming):
        super().__init__(parent)
        layout = _window(self, "确认导入剧情记忆", 760, 492)
        self.current = current
        additions = incoming.keys() - current.keys()
        changes = [(k, current.get(k, ""), v) for k, v in incoming.items() if current.get(k) != v]
        conflicts = len(changes) - len(additions)
        summary = f"新增 {len(additions)} 条    ·    冲突 {conflicts} 条    ·    相同 {len(incoming) - len(changes)} 条"
        layout.addLayout(row(label("合并剧情记忆", "headline"), None, label(summary, "field")))
        layout.addWidget(
            label("默认只勾选新增项。勾选冲突项后，文件中的备注会替换现有备注。", "hint", wrap=True)
        )
        sheet, content = panel(1, 0)
        layout.addWidget(sheet, 1)
        self.model = ReviewRows()
        self.model.columns = ["采用", "日文锚词", "现有备注", "文件备注"]
        self.model.selected = additions.copy()
        self.model.allowed = {key for key, _, _ in changes}
        self.model.reset(sorted(changes, key=lambda item: item[0] in additions))
        self.table = Table(self.model, 38)
        self.table.columns(56, 120, STRETCH, STRETCH)
        Delegate(self.table)
        content.addWidget(self.table, 1)
        self.detail = memo(height=84, kind="source")
        self.detail.setReadOnly(True)
        self.detail.setAccessibleName("所选条目的完整备注")
        layout.addWidget(self.detail)
        added = button("只选新增", kind="flat")
        none = button("全不选", kind="flat")
        self.status = label("", "hint", wrap=True)
        cancel = button("取消")
        self.apply = button("合并所选", "ok", "primary")
        line = row(added, none, self.status, cancel, self.apply)
        line.setStretch(2, 1)
        layout.addLayout(line)
        added.clicked.connect(lambda: self._choose(additions))
        none.clicked.connect(lambda: self._choose(()))
        cancel.clicked.connect(self.reject)
        self.apply.clicked.connect(self.accept)
        self.table.selectionModel().currentRowChanged.connect(self._show_row)
        self.table.enteredRow.connect(self._toggle)
        self.model.selectionChanged.connect(self._count)
        self.table.selectRow(0)
        self._count()

    def _show_row(self, index):
        if index.isValid():
            key, prior, new = self.model.items[index.row()]
            self.detail.setPlainText(f"{key}\n现有    {prior or '（新增）'}\n文件    {new}")

    def _choose(self, keys):
        self.model.selected = set(keys)
        self.model.notify()
        self._count()

    def _toggle(self):
        index = self.table.currentIndex().siblingAtColumn(0)
        state = Qt.Unchecked if index.data(Qt.CheckStateRole) == Qt.Checked else Qt.Checked
        self.model.setData(index, state, Qt.CheckStateRole)

    def _count(self):
        chosen = self.model.selected
        replace = len(chosen & self.current.keys())
        total = len(self.current) + len(chosen) - replace
        self.apply.setEnabled(bool(chosen) and total <= _LIMIT)
        self.apply.setText(f"合并 {len(chosen)} 条")
        restyle(self.status, "danger" if total > _LIMIT else "hint")
        self.status.setText(
            f"超过上限，请少选 {total - _LIMIT} 条新增项。"
            if total > _LIMIT
            else f"将替换 {replace} 条，合并后共 {total} 条。"
        )


class NotesDialog(QDialog):
    def __init__(self, parent: QWidget, notes: dict[str, str], unity: bool):
        super().__init__(parent)
        self.host = parent.window() if parent else None
        self.validate = unity_notes if unity else rpg_notes
        self.notes = self.validate(notes)
        self.entries = self.notes.copy()
        self.selected = None
        layout = _window(self, "剧情记忆", 874, 550)
        self.count = label("", "count")
        self.load = button("导入 JSON", "upload")
        self.export = button("导出 JSON", "download")
        layout.addLayout(
            row(
                image_icon("book", VIOLET, 21),
                label("剧情记忆", "headline"),
                self.count,
                None,
                self.load,
                self.export,
            )
        )
        hint = "原文出现锚词时，模型会收到对应的剧情备注，每次最多 3 条。"
        hint += "更新游戏插件配置前请重新预览。" if unity else "已有译文保持不变。"
        layout.addWidget(label(hint, "hint", wrap=True))
        body = row(gap=12)
        layout.addLayout(body, 1)
        sheet, left = panel(1, 0)
        body.addWidget(sheet, 1)
        self.search = edit("搜索日文锚词或中文备注", search=True)
        self.search.setAccessibleName("搜索剧情记忆")
        self.add = button("新建", "add", "soft", "新建记忆  Ctrl+N")
        left.addLayout(row(self.search, self.add, margins=12))
        self.model = RowsModel(["日文锚词", "剧情备注"], lambda key: (key, self.entries.get(key)))
        self.table = Table(self.model, 42)
        self.table.columns(130, STRETCH)
        Delegate(self.table)
        left.addWidget(self.table, 1)
        self.empty = label("", "hint", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        left.addWidget(self.empty, 1)
        left.addWidget(divider())
        self.results = label("", "hint")
        self.clear = button("清空全部", kind="flat")
        left.addLayout(row(self.results, None, self.clear, margins=(14, 4, 10, 4)))
        self._editor(body)
        self.status = label("", "hint", wrap=True)
        self.cancel = button("取消")
        self.apply = button("应用更改", "ok", "primary")
        footer = row(self.status, self.cancel, self.apply)
        footer.setStretch(0, 1)
        layout.addLayout(footer)

        self.load.clicked.connect(self.import_notes)
        self.export.clicked.connect(self.export_notes)
        self.add.clicked.connect(self._new)
        self.clear.clicked.connect(self._clear)
        self.cancel.clicked.connect(self.reject)
        self.apply.clicked.connect(self.accept)
        self.search.textChanged.connect(self._filter)
        self.table.selectionModel().currentRowChanged.connect(self._select)
        self.table.enteredRow.connect(self.note.setFocus)
        QShortcut(QKeySequence.Find, self, self._search)
        QShortcut(QKeySequence.New, self, self._new)
        QShortcut(QKeySequence("Ctrl+Return"), self, self._stage)
        self._refresh(next(iter(self.entries), None))
        (self.search if self.entries else self.anchor).setFocus()

    def _editor(self, body):
        self.editor, layout = panel(0, 0)
        self.editor.setFixedWidth(302)
        body.addWidget(self.editor)
        content = QWidget()
        layout.addWidget(scroll(content), 1)
        form = box(content, gap=8, margins=15)
        self.heading = label("", "section")
        form.addLayout(row(image_icon("edit", VIOLET), self.heading, None))
        self.anchor = edit("原文中的人名或关键词")
        self.note = memo("人物关系、称谓或语气要求", height=96)
        self.anchor_count, self.note_count = label("", "hint"), label("", "hint")
        for title, control, counter in (
            ("日文锚词", self.anchor, self.anchor_count),
            ("剧情备注", self.note, self.note_count),
        ):
            caption = label(title, "field")
            caption.setBuddy(control)
            control.setAccessibleName(title)
            counter.setToolTip("按 UTF-16 单元计数，部分字符占两个单元。")
            form.addLayout(row(caption, None, counter))
            form.addWidget(control)
            control.textChanged.connect(self._changed)
        self.tip = label(
            "锚词至少两个字符，包含假名或汉字。备注写成一行，避免标签、脚本和控制符。", "hint", wrap=True
        )
        form.addWidget(self.tip)
        form.addStretch()
        self.delete = button("", "trash", "danger", "移除此条记忆")
        self.reset = button("重置")
        self.stage = button("加入列表", kind="soft", tip="更新列表  Ctrl+Enter")
        layout.addLayout(row(self.delete, None, self.reset, self.stage, margins=(16, 4, 16, 16)))
        self.delete.clicked.connect(self._remove)
        self.reset.clicked.connect(lambda: self._fill(self.selected))
        self.stage.clicked.connect(self._stage)
        self.anchor.returnPressed.connect(self.note.setFocus)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.editor.setFixedWidth(270 if self.width() < 680 else 302)
        self.table.setColumnWidth(0, 104 if self.width() < 720 else 130)
        self.note.setFixedHeight(max(56, min(114, self.height() - 405)))
        self.tip.setVisible(self.height() >= 450)

    def _report(self, text, kind="hint"):
        restyle(self.status, kind)
        self.status.setText(text)

    def _confirm(self, title, text, verb):
        prompt = QMessageBox(self)
        prompt.setWindowTitle(title)
        prompt.setTextFormat(Qt.PlainText)
        prompt.setText(text)
        approve = prompt.addButton(verb, QMessageBox.AcceptRole)
        cancel = prompt.addButton("取消", QMessageBox.RejectRole)
        prompt.setDefaultButton(cancel)
        prompt.setEscapeButton(cancel)
        prompt.exec()
        confirmed = prompt.clickedButton() == approve
        prompt.deleteLater()
        return confirmed

    def _search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _filter(self):
        query = self.search.text().strip().casefold()
        keys = [k for k, v in self.entries.items() if query in k.casefold() or query in v.casefold()]
        if query and not self.dirty and self.selected not in keys:
            self._fill(keys[0] if keys else None)
        with blocked(self.table.selectionModel()):
            self.model.reset(keys)
            if self.selected in keys:
                self.table.selectRow(keys.index(self.selected))
        self.table.setVisible(bool(keys))
        self.empty.setVisible(not keys)
        self.empty.setText("没有匹配的记忆" if query else "还没有剧情记忆。填写右侧表单或导入 JSON。")
        self.results.setText(f"找到 {len(keys)} 条" if query else f"共 {len(keys)} 条")
        self.count.setText(f"{len(self.entries)} / {_LIMIT}")
        self.clear.setEnabled(bool(self.entries))

    def _fill(self, key):
        self.selected = key
        with blocked(self.anchor), blocked(self.note):
            self.anchor.setText(key or "")
            self.note.setPlainText(self.entries.get(key, ""))
        self.heading.setText("编辑记忆" if key else "新建记忆")
        self.stage.setText("更新此条" if key else "加入列表")
        self.delete.setEnabled(bool(key))
        self._changed()

    def _refresh(self, key=None):
        with blocked(self.search):
            self.search.clear()
        self._fill(key)
        self._filter()

    def _changed(self):
        src, value = self.anchor.text(), self.note.toPlainText()
        for text, counter, maximum in ((src, self.anchor_count, 48), (value, self.note_count, 128)):
            length = len(text.encode("utf-16-le", errors="surrogatepass")) // 2
            counter.setText(f"{length} / {maximum}")
            restyle(counter, "danger" if length > maximum else "hint")
        self.dirty = (src, value) != (self.selected or "", self.entries.get(self.selected, ""))
        self.stage.setEnabled(self.dirty)
        self.reset.setEnabled(self.dirty)
        self.export.setEnabled(bool(self.entries or self.dirty))
        self._report("导出和应用都会包含正在编辑的内容。" if self.dirty else "取消将放弃本次编辑。")

    def _leave(self):
        return not self.dirty or self._confirm("尚未更新列表", "放弃正在编辑的这条记忆吗？", "放弃此条")

    def _select(self, index):
        if index.isValid():
            key = self.model.items[index.row()]
            if self.selected == key:
                return
            if self._leave():
                self._fill(key)
            else:
                self._filter()

    def _new(self):
        if self._leave():
            self._refresh()
            self.anchor.setFocus()

    def _remove(self):
        if self.selected and self._confirm(
            "移除记忆", f"移除「{self.selected}」和对应的剧情备注吗？", "移除"
        ):
            del self.entries[self.selected]
            self._refresh()

    def _clear(self):
        if self._confirm(
            "清空剧情记忆", f"清空全部 {len(self.entries)} 条记忆和正在编辑的内容吗？", "清空全部"
        ):
            self.entries.clear()
            self._refresh()

    def _draft(self):
        values = self.entries.copy()
        if self.dirty:
            key = self.anchor.text()
            if key != self.selected and key in values:
                raise ValueError("锚词已存在，请在列表中选择对应记忆后编辑。")
            if self.selected and key != self.selected:
                del values[self.selected]
            values[key] = self.note.toPlainText()
        return self.validate(values)

    def _stage(self):
        if not self.dirty:
            return
        try:
            self.entries = self._draft()
        except ValueError as exc:
            self._report(str(exc), "danger")
            return
        self._refresh(self.anchor.text())
        self._report("列表已更新，点击「应用更改」后生效。", "good")

    def accept(self):
        try:
            self.notes = self._draft()
        except ValueError as exc:
            self._report(str(exc), "danger")
            return
        super().accept()

    def import_notes(self):
        try:
            current = self._draft()
            name, _ = QFileDialog.getOpenFileName(self, "导入剧情记忆", "", _FILES)
            if not name:
                return
            incoming = self.validate(read_json(Path(name))[0])
            if all(current.get(k) == v for k, v in incoming.items()):
                self._report("没有需要合并的剧情记忆。")
                return
            dialog = _ImportDialog(self, current, incoming)
            result = dialog.exec()
            selected = dialog.model.selected
            dialog.deleteLater()
            if result != QDialog.Accepted:
                return
            chosen = {k: v for k, v in incoming.items() if k in selected}
            self.entries = self.validate({**current, **chosen})
            self._refresh(next(iter(chosen), None))
            self._report(f"已合并 {len(chosen)} 条，点击「应用更改」后生效。", "good")
        except ValueError as exc:
            self._report(str(exc), "danger")
        except OSError:
            self._report("无法读取剧情记忆，请检查文件与权限。", "danger")

    def export_notes(self):
        try:
            values = self._draft()
            payload = json_bytes(values)
            if hasattr(self.host, "write_output"):
                if not self.host.write_output("剧情记忆.json", payload):
                    return
            else:
                name, _ = QFileDialog.getSaveFileName(self, "导出剧情记忆", "剧情记忆.json", _FILES)
                if not name:
                    return
                path = Path(name)
                if (
                    path.suffix.lower() != ".json"
                    or path.is_symlink()
                    or path.exists()
                    and (not plain(path) or not path.is_file())
                ):
                    raise ValueError("请另选普通 JSON 文件。")
                atomic_write(path, payload)
            self._report(f"已导出当前 {len(values)} 条记忆。", "good")
        except ValueError as exc:
            self._report(str(exc), "danger")
        except OSError:
            self._report("无法导出剧情记忆，请检查目录与权限。", "danger")
