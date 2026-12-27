"""Read-only, step-by-step preview from an immutable selection and task request."""

from functools import partial

from PySide6.QtCore import Qt, QThreadPool, QTimer, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QStackedWidget, QWidget

from .harness import runner
from .harness.project import Snapshot
from .icons import VIOLET
from .jobs import Job
from .tables import Delegate, RowsModel
from .widgets import (
    STRETCH,
    Segment,
    Table,
    blocked,
    box,
    button,
    edit,
    image_icon,
    label,
    memo,
    panel,
    restyle,
    row,
    spin,
)

_TABS = {
    "model": ("输入内容", "系统提示"),
    "sakura": ("候选词", "模板说明"),
    "local": ("规则结果", "规则说明"),
}
_KINDS = {
    "model": "分析模型输入",
    "sakura": "只提交候选词",
    "local": "本地规则",
    "skip": "本步无需请求",
}


def _ranges(lines):
    """Compress only adjacent project IDs. Filtering must never imply skipped rows are sent."""
    first = last = lines[0].id
    parts = []
    for line in lines[1:]:
        if line.id != last + 1:
            parts.append(str(first) if first == last else f"{first}–{last}")
            first = line.id
        last = line.id
    parts.append(str(first) if first == last else f"{first}–{last}")
    return "、".join(parts)


def _scope(request, length):
    mode = request.scope_mode
    name = runner.SCOPES[mode]
    if mode == "range":
        end = length if request.end is None else request.end
        name = f"第 {request.start} 至 {end} 行" if end != request.start else f"第 {end} 行"
    elif mode == "scene":
        name = f"第 {request.start} 行所在场景"
    if request.focus not in ("all", mode):
        focus = runner.SCOPES[request.focus]
        name = focus if mode == "all" else f"{name} · 限{focus}"
    return name


class _Steps(RowsModel):
    """The table reads only visible schedule entries, even for a large selection."""

    def __init__(self):
        super().__init__(["步骤", "轮次", "技能", "行数", "本步工程行号"], self._cells)

    def load(self, plan, budget):
        self.beginResetModel()
        self.plan = plan
        self.budget = budget
        self.items = range(len(plan.steps))
        self.endResetModel()

    def _cells(self, index):
        step = self.plan.steps[index]
        return (
            index + 1,
            index // self.budget + 1,
            runner.SKILLS[step.skill],
            len(step.lines),
            _ranges(step.lines),
        )


def _prepare(snapshot, request, step, job):
    if job.stop.is_set():
        return None
    if step is None:
        return runner.schedule(snapshot, request)
    return runner.preview(snapshot, request, step)


class PreviewDialog(QDialog):
    def __init__(self, parent: QWidget, snapshot: Snapshot, request: runner.Request):
        super().__init__(parent)
        self.snapshot = snapshot
        self.request = request
        self.plan = self.pending = self.data = None
        self.timer = QTimer(self, singleShot=True, interval=80)
        self.timer.timeout.connect(self._load)
        self.setObjectName("canvas")
        self.setWindowTitle("预览输入")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        screen = self.screen().availableGeometry()
        compact = screen.height() < 560
        root = box(self, gap=5 if compact else 11, margins=10 if compact else 18)
        root.addLayout(
            row(
                image_icon("file", VIOLET, 21),
                label("预览输入", "headline"),
                label(runner.MODES.get(request.mode, "分析任务"), "count"),
                None,
                image_icon("shield", VIOLET),
                label("只读预览 · 不会发送", "accent"),
            )
        )
        summary, info = panel((10, 6, 10, 6), 4) if compact else panel((14, 11, 14, 11), 7)
        root.addWidget(summary)
        self.scope = label("正在计算选区和步骤…", "field", wrap=True)
        self.budget = label("", "hint", wrap=True)
        info.addWidget(self.scope)
        info.addWidget(self.budget)
        self.navigation = QWidget()
        nav = box(self.navigation, gap=7, horizontal=True)
        self.prev = button("", "back", tip="上一步  Alt+←")
        self.next = button("", "right", tip="下一步  Alt+→")
        self.step = spin(1, 1, 1)
        self.step.setAccessibleName("预览第几步")
        self.step.setKeyboardTracking(False)
        self.step.setFixedWidth(112)
        self.total = label("", "field")
        self.round = label("", "hint")
        self.skill = label("", "count")
        nav.addWidget(self.prev)
        nav.addWidget(self.step)
        nav.addWidget(self.total)
        nav.addWidget(self.next)
        nav.addStretch()
        nav.addWidget(self.round)
        nav.addWidget(self.skill)
        root.addWidget(self.navigation)
        self.range_title = label("本步行号", "field")
        self.lines = edit("等待分批")
        self.lines.setReadOnly(True)
        self.lines.setClearButtonEnabled(False)
        self.lines.setAccessibleName("当前步骤的全部工程行号")
        self.range_title.setBuddy(self.lines)
        self.line_count = label("", "hint")
        root.addLayout(row(self.range_title, self.lines, self.line_count))
        card, content = panel(8, 6) if compact else panel(12, 9)
        root.addWidget(card, 1)
        user, system = _TABS.get(request.mode, _TABS["model"])
        self.tabs = Segment({"user": user, "system": system, "steps": "步骤清单"})
        self.kind = label("", "hint")
        self.copy = button("复制选中", "copy", "mini", "复制已选中的纯文本  Ctrl+C")
        self.copy.setEnabled(False)
        content.addLayout(row(self.tabs, None, self.kind, self.copy))
        self.pages = QStackedWidget()
        content.addWidget(self.pages, 1)
        self.text = memo("正在准备预览…", kind="source")
        self.text.setReadOnly(True)
        self.text.setUndoRedoEnabled(False)
        self.text.setAccessibleName("本步预览内容")
        self.pages.addWidget(self.text)
        self.model = _Steps()
        self.table = Table(self.model, 38)
        self.table.columns(78, 70, 103, 60, STRETCH)
        self.table.setAccessibleName("全部分析步骤，双击或按回车查看内容")
        Delegate(self.table, badges=(2,), secondary=(1, 3))
        self.pages.addWidget(self.table)
        self.notice = label(
            "预览可能包含游戏原文、译文和术语。不会修改工程或保存任务记录。", "hint", wrap=True
        )
        self.close_button = button("关闭", kind="primary")
        actions = row(self.notice, self.close_button, gap=12)
        actions.setStretch(0, 1)
        root.addLayout(actions)
        self.navigation.setEnabled(False)
        self.tabs.setEnabled(False)
        self.close_button.clicked.connect(self.reject)
        self.prev.clicked.connect(self.step.stepDown)
        self.next.clicked.connect(self.step.stepUp)
        self.step.valueChanged.connect(self._select)
        self.tabs.changed.connect(self._tab)
        self.text.copyAvailable.connect(self.copy.setEnabled)
        self.copy.clicked.connect(self.text.copy)
        self.table.selectionModel().currentRowChanged.connect(self._jump)
        self.table.enteredRow.connect(lambda: self._tab("user"))
        self.table.doubleClicked.connect(lambda _: self._tab("user"))
        QShortcut(QKeySequence("Alt+Left"), self, self.prev.click)
        QShortcut(QKeySequence("Alt+Right"), self, self.next.click)
        self.text.setFocus()
        self.resize(min(800, screen.width() - 36), min(606, screen.height() - 74))
        self._start(0)

    def _start(self, number):
        step = self.plan.steps[number - 1] if number else None
        self.active = number
        self.pending = Job(partial(_prepare, self.snapshot, self.request, step))
        self.pending.events.ended.connect(self._complete, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(self.pending)

    @Slot(object, object)
    def _complete(self, data, error):
        if self.pending is None or self.sender() is not self.pending.events:
            return
        self.pending = None
        if not self.active:
            if error:
                restyle(self.scope, "danger")
                self.scope.setText(error)
                self.text.setPlaceholderText("请关闭预览并调整范围或技能。")
                return
            self._scheduled(data)
        elif self.active != self.step.value():
            # At most one preview is running. Coalesce further edits while it finishes.
            if not self.timer.isActive():
                self._load()
        elif error:
            self.kind.setText("预览失败")
            self.text.setPlaceholderText("本步暂时无法预览，请核对任务设置或查看其他步骤。")
        else:
            self.data = data
            self._render()

    def _scheduled(self, plan):
        self.plan = plan
        request = self.request
        count = len(plan.steps)
        budget = request.max_batches
        scope = f"{_scope(request, len(self.snapshot.lines))}    ·    选中 {plan.selected:,} 行"
        if plan.skipped:
            scope += f"    ·    跳过 {plan.skipped:,} 行空白或过长文本"
        self.scope.setText(scope)
        calls = (
            "仅执行本地规则，不调用模型"
            if request.mode == "local"
            else f"首轮最多 {min(count + request.cross_checks, budget)} 次生成，格式协商和重试另计"
        )
        if request.cross_checks:
            calls += (
                f"。下表列出固定步骤。另按结果最多复查 {request.cross_checks} 项，"
                "每项会发送候选、相关资料和原选区内最多 12 条匹配摘录，占一步。"
            )
        self.budget.setText(f"每批最多 {request.batch} 行    ·    每轮最多 {budget} 步    ·    {calls}")
        self.total.setText(f"/ {count:,} 步")
        self.model.load(plan, budget)
        self.step.setMaximum(count)
        self.navigation.setEnabled(True)
        self.tabs.setEnabled(True)
        self._select(1)

    def _select(self, number):
        self.timer.stop()
        self.data = None
        self.text.clear()
        self.text.setPlaceholderText("正在整理本步内容…")
        self.kind.setText("双击或回车查看内容" if self.tabs.value == "steps" else "")
        step = self.plan.steps[number - 1]
        self.prev.setEnabled(number > 1)
        self.next.setEnabled(number < len(self.plan.steps))
        self.skill.setText(runner.SKILLS[step.skill])
        turn = (number - 1) // self.request.max_batches + 1
        self.round.setText(f"第 {turn:,} 轮")
        self.lines.setText(_ranges(step.lines))
        self.lines.setCursorPosition(0)
        self.lines.setToolTip(self.lines.text())
        self.line_count.setText(f"{len(step.lines)} 行")
        if self.tabs.value == "steps":
            self._highlight()
        else:
            self.timer.start()

    def _load(self):
        if self.plan and self.data is None and not self.pending and self.tabs.value != "steps":
            self._start(self.step.value())

    def _jump(self, index):
        if index.isValid():
            self.step.setValue(index.row() + 1)

    def _highlight(self):
        index = self.step.value() - 1
        if self.table.currentIndex().row() != index:
            with blocked(self.table.selectionModel()):
                self.table.selectRow(index)
            self.table.scrollTo(self.model.index(index, 0))

    def _tab(self, key):
        self.tabs.select(key)
        listing = key == "steps"
        self.pages.setCurrentIndex(int(listing))
        self.copy.setVisible(not listing)
        if listing:
            self._highlight()
            self.table.setFocus()
        else:
            self._load()
        self._render()

    def _render(self):
        key = self.tabs.value
        if key == "steps":
            self.kind.setText("双击或回车查看内容")
        elif self.data is not None:
            self.kind.setText(_KINDS[self.data["kind"]])
            self.text.setPlainText(self.data[key])
            self.text.verticalScrollBar().setValue(0)
        else:
            self.kind.clear()

    def done(self, result):
        self.timer.stop()
        if self.pending:
            self.pending.stop.set()
            self.pending = None
        super().done(result)
