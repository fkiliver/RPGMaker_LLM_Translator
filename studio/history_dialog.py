"""Select a local assistant run. Opening a record never starts a model call."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox, QWidget

from .harness.store import HISTORY_LIMIT, ConflictError, Store
from .icons import VIOLET
from .tables import Delegate, RowsModel, when
from .widgets import (
    STRETCH,
    Table,
    box,
    button,
    divider,
    image_icon,
    label,
    memo,
    panel,
    restyle,
    row,
)

_STATUS = {
    "running": "进行中",
    "paused": "已暂停",
    "failed": "失败",
    "ready": "待复核",
    "applied": "已应用",
}
_SKILLS = {"terms": "术语", "story": "剧情", "review": "校对"}
_MODES = {"model": "分析模型", "local": "本地规则", "sakura": "专用翻译模型"}
_SCOPE = {
    "all": "全部条目",
    "translated": "已译条目",
    "issues": "问题条目",
    "selected": "选中条目",
    "visible": "筛选结果",
    "sample": "跨场景抽样",
    "scene": "当前场景",
    "range": "指定范围",
}


def _workflow(config):
    return " → ".join(_SKILLS.get(k, "分析") for k in config.get("skills", [])) or "分析"


def _scope_name(config):
    mode = config.get("scope_mode", "all")
    focus = config.get("focus", "all")
    if mode == "range" and "start" in config and "end" in config:
        name = f"第 {config['start']} 至 {config['end']} 行"
    elif mode in ("selected", "visible", "sample") and config.get("ids"):
        name = f"{_SCOPE[mode]}（{len(config['ids'])} 条）"
    elif mode == "scene" and config.get("start"):
        name = f"第 {config['start']} 行所在场景"
    else:
        name = _SCOPE.get(mode, "指定范围")
    if focus in ("issues", "translated") and focus != mode:
        return _SCOPE[focus] if mode == "all" else name + "中的" + _SCOPE[focus]
    return name


class HistoryDialog(QDialog):
    """Only return an id. The caller checks the live project again before using it."""

    def __init__(self, parent: QWidget, store: Store, scope: str, fingerprint: str):
        super().__init__(parent)
        self.store = store
        self.scope = scope
        self.fingerprint = fingerprint
        self.run_id = None
        self.setObjectName("canvas")
        self.setWindowTitle("助手任务历史")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        root = box(self, gap=12, margins=18)
        self.count = label("", "count")
        self.refresh = button("刷新", "refresh")
        root.addLayout(
            row(
                image_icon("history", VIOLET, 22),
                label("助手任务历史", "headline"),
                self.count,
                None,
                self.refresh,
            )
        )
        root.addWidget(
            label(
                f"仅显示当前工程。任务说明、进度和建议保存在本机，最多保留 {HISTORY_LIMIT} 条。"
                "密钥和接口报文不会保存。",
                "hint",
                wrap=True,
            )
        )

        frame, body = panel(1, 0)
        root.addWidget(frame, 1)
        self.model = RowsModel(
            ["更新时间", "任务说明", "工作流", "进度（步）", "模型调用", "状态"], self._cells
        )
        self.table = Table(self.model, 44)
        self.table.setAccessibleName("当前工程的助手任务")
        self.table.columns(105, STRETCH, 164, 96, 82, 88)
        Delegate(self.table, secondary=(0,), badges=(5,))
        body.addWidget(self.table, 1)
        self.empty = label("", "hint", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        body.addWidget(self.empty, 1)
        self.details, details = panel(0, 0, "paper")
        body.addWidget(self.details)
        details.addWidget(divider())
        self.summary = label("", "field", wrap=True)
        details.addLayout(row(self.summary, margins=(14, 10, 14, 0)))
        self.detail = memo(kind="source", height=88)
        self.detail.setAccessibleName("任务说明与分析设置")
        self.detail.setReadOnly(True)
        details.addLayout(row(self.detail, margins=(14, 9, 14, 14)))

        self.notice = label("", "hint", wrap=True)
        root.addWidget(self.notice)
        self.remove = button("删除记录", "trash", "danger")
        self.cancel = button("取消")
        self.open_task = button("打开任务", "arrow", "primary")
        root.addLayout(row(self.remove, None, self.cancel, self.open_task))
        self.table.selectionModel().selectionChanged.connect(self._show_selection)
        self.table.enteredRow.connect(self.accept)
        self.refresh.clicked.connect(self._reload)
        self.cancel.clicked.connect(self.reject)
        self.remove.clicked.connect(self._delete)
        self.open_task.clicked.connect(self.accept)
        self._reload()
        bounds = self.screen().availableGeometry()
        self.resize(min(904, bounds.width() - 28), min(596, bounds.height() - 56))

    def _cells(self, task):
        config = task["config"]
        stale = task["stats"].get("applied_to", task["fingerprint"]) != self.fingerprint
        return (
            when(task["updated"]),
            " ".join(config.get("instruction", "").split()) or "未填写说明",
            _workflow(config),
            f"{task['done']} / {task['total']}",
            f"{task['stats'].get('calls', 0)} 次",
            "已失效" if stale else _STATUS[task["status"]],
        )

    def _selected(self):
        selection = self.table.selectionModel().selectedRows()
        return self.model.items[selection[0].row()] if selection else None

    def _notify(self, text, kind="hint"):
        restyle(self.notice, kind)
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def _reload(self):
        previous = self._selected()
        try:
            rows = self.store.recent(self.scope, limit=HISTORY_LIMIT)
        except ValueError:
            rows = None
        self.model.reset(rows or [])
        self.count.setText(f"{len(self.model.items)} 条")
        self.table.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.remove.setVisible(bool(rows))
        if rows:
            index = next((i for i, task in enumerate(rows) if previous and previous["id"] == task["id"]), 0)
            self.table.selectRow(index)
            self.table.setFocus()
        self._show_selection()
        if rows is None:
            self.empty.setText("暂时无法读取任务历史。请检查本机应用数据目录后刷新。")
            restyle(self.empty, "danger")
        else:
            self.empty.setText("当前工程还没有助手任务。开始分析后，可以在这里查看进度。")
            restyle(self.empty, "hint")

    def _show_selection(self):
        task = self._selected()
        self.details.setVisible(bool(task))
        self.open_task.setEnabled(bool(task))
        self.remove.setEnabled(bool(task))
        self.open_task.setText("打开任务")
        if not task:
            self.detail.clear()
            self.summary.clear()
            self._notify("")
            return
        config = task["config"]
        mode = _MODES.get(config.get("mode"), "助手分析")
        summary = [_STATUS[task["status"]], mode, _scope_name(config)]
        stats = task["stats"]
        shown = len(config.get("ids", ())) if config.get("scope_mode") in ("selected", "visible", "sample") else 0
        if type(stats.get("selected")) is int and stats["selected"] != shown:
            summary.append(f"纳入 {stats['selected']} 条")
        if type(stats.get("count")) is int:
            summary.append(f"建议 {stats['count']} 条")
        self.summary.setText("    ·    ".join(summary))
        lines = [config.get("instruction", "").strip() or "未填写任务说明"]
        if config.get("model"):
            lines.append("模型    " + config["model"])
        if task["error"]:
            note = "上次错误" if task["status"] == "failed" else "进度说明"
            lines.append(note + "    " + task["error"])
        self.detail.setPlainText("\n".join(lines))
        if task["stats"].get("applied_to", task["fingerprint"]) != self.fingerprint:
            self.open_task.setText("只读打开")
            self._notify("工程内容已变化，这条记录已失效。仍可查看建议，不能继续分析或应用。", "warning")
        else:
            self._notify("打开任务只会载入已保存的进度和建议，不会调用模型。")

    def accept(self):
        task = self._selected()
        if task:
            self.run_id = task["id"]
            super().accept()

    def reject(self):
        self.run_id = None
        super().reject()

    def _delete(self):
        task = self._selected()
        if not task:
            return
        prompt = QMessageBox(self)
        prompt.setWindowTitle("删除任务记录")
        prompt.setTextFormat(Qt.PlainText)
        prompt.setText("删除这条本机记录？任务进度和建议将无法恢复。已应用到工程的修改会保留。")
        prompt.setInformativeText("    ·    ".join(self._cells(task)[:2])[:90])
        remove = prompt.addButton("删除记录", QMessageBox.DestructiveRole)
        cancel = prompt.addButton("取消", QMessageBox.RejectRole)
        prompt.setDefaultButton(cancel)
        prompt.setEscapeButton(cancel)
        prompt.exec()
        confirmed = prompt.clickedButton() == remove
        prompt.deleteLater()
        if not confirmed:
            return
        try:
            self.store.delete(self.scope, task["id"], expected_rev=task["rev"])
        except ConflictError:
            self._reload()
            self._notify("该任务已在其他窗口更新或删除。请核对最新记录。", "warning")
            return
        except ValueError:
            self._notify("未能删除记录，请刷新任务历史后重试。", "danger")
            return
        self._reload()
