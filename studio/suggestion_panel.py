"""A virtualized proposal inbox with editable targets and links to source evidence."""

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSplitter, QWidget

from .harness import approval
from .harness.runner import proposals
from .icons import VIOLET
from .tables import Delegate, ReviewRows
from .widgets import (
    STRETCH,
    Elide,
    Table,
    blocked,
    box,
    button,
    checkbox,
    choice,
    divider,
    edit,
    image_icon,
    label,
    memo,
    options,
    panel,
    restyle,
    row,
)


class ChoiceRows(ReviewRows):
    """Selecting another reading replaces the choice for the same source, even across filters."""

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.groups = {}

    def setData(self, index, value, role=Qt.EditRole):
        replacing = False
        if (
            index.isValid()
            and index.column() == 0
            and role == Qt.CheckStateRole
            and value in (Qt.Checked, Qt.Checked.value)
        ):
            i = self.items[index.row()][0]
            if i in self.allowed:
                if not self.panel.items[i].target.strip():
                    self.panel.target.setFocus()
                    self.panel.owner.app.toast("请先填写译名，再勾选这条建议", warning=True)
                    return False
                others = self.groups.get(approval.key(self.panel.items[i]), set()) - {i}
                replacing = bool(others & self.selected)
                self.selected.difference_update(others)
        result = super().setData(index, value, role)
        if replacing:
            self.notify()
            self.panel.owner.app.toast("已改选同一原文的新建议。每个词条或记忆只采用一种写法。")
        return result


class SuggestionPanel(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.items = self.originals = []
        self.states = []
        self.cursor = None
        self.snapshot = None
        self.readonly = True
        root = box(self, 10)
        bar, top = panel((13, 8, 13, 8), 10, "tint", True)
        self.state = label("待分析", "accent")
        self.summary = Elide("", "field")
        self.resume = owner.bind(button("继续执行", "play", "soft"), owner.resume)
        self.undo = owner.bind(button("撤销写入", "undo"), owner.revert)
        self.follow = owner.bind(button("继续校对", "arrow", "soft"), owner.follow_up)
        self.apply = owner.bind(button("写入所选", "ok", "primary"), owner.apply)
        for w in (self.state, self.summary, self.resume, self.undo, self.follow, self.apply):
            top.addWidget(w, int(w is self.summary))
        root.addWidget(bar)
        self.message = label(kind="warning", wrap=True)
        self.message.hide()
        root.addWidget(self.message)
        self.split = QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(12)
        root.addWidget(self.split, 1)
        sheet, left = panel(1, 0)
        self.split.addWidget(sheet)
        self.search = edit("搜索原文或建议", search=True)
        self.filter = choice(
            {
                "all": "全部建议",
                **approval.KINDS,
                "attention": "待处理",
                "audited": "已复查",
                "chosen": "已勾选",
            }
        )
        self.filter.setFixedWidth(112)
        self.choose_new = owner.bind(
            button("勾选新增", kind="mini", tip="仅勾选当前列表中的新增项，不含冲突、锁定和译文"),
            self.choose,
        )
        self.deselect = owner.bind(button("清空勾选", kind="mini"), self.clear)
        left.addLayout(
            row(self.search, self.filter, self.choose_new, self.deselect, margins=(10, 10, 10, 10), gap=6)
        )
        self.model = ChoiceRows(self)
        self.model.columns = ["选择", "类型", "原文", "建议", "审核"]
        self.model.cells = self.cells
        self.model.selectionChanged.connect(self.count)
        self.table = Table(self.model, 42)
        self.table.columns(49, 56, STRETCH, STRETCH, 86)
        Delegate(self.table, badges=(4,), secondary=(1,))
        self.table.selectionModel().currentRowChanged.connect(self.focus_row)
        self.table.enteredRow.connect(self.toggle)
        self.search.textChanged.connect(self.refilter)
        self.filter.currentIndexChanged.connect(self.refilter)
        left.addWidget(self.table, 1)
        self.none = label("暂无建议", "hint", wrap=True)
        self.none.setAlignment(Qt.AlignCenter)
        left.addWidget(self.none, 1)
        left.addWidget(divider())
        self.total = Elide("", "hint")
        left.addLayout(row(self.total, margins=(12, 9, 12, 9)))
        self.detail, right = panel((15, 12, 15, 12), 7)
        self.split.addWidget(self.detail)
        self.detail.setMinimumWidth(274)
        self.split.setSizes([625, 357])
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.title = Elide("审核详情", "section")
        self.confidence = label("", "tag")
        self.recheck = owner.bind(
            button("复查", "spark", "mini", "用分析模型核对选区内的更多证据"), owner.recheck
        )
        right.addLayout(row(image_icon("edit", VIOLET), self.title, self.confidence, self.recheck))
        self.current = Elide("", "hint")
        right.addWidget(self.current)
        self.target = memo("输入核对后的译名、记忆或译文", kind="target")
        right.addWidget(self.target, 2)
        self.lock = checkbox("锁定译名", tip="翻译时强制保留。请先确认不会误匹配更长的词。")
        self.reset_value = owner.bind(button("恢复建议", kind="mini"), self.restore)
        self.pick = owner.bind(button("勾选此条", "ok", "mini"), self.toggle)
        right.addLayout(row(self.lock, None, self.reset_value, self.pick))
        self.reason = memo(kind="source")
        self.reason.setReadOnly(True)
        right.addWidget(self.reason, 1)
        self.citations = choice()
        self.citations.setFixedWidth(120)
        self.locate = owner.bind(
            button("去校对", "arrow", "mini"), lambda: owner.jump(self.citations.currentData())
        )
        right.addLayout(row(label("出处", "field"), self.citations, None, self.locate))
        self.detail_text = memo(kind="source")
        self.detail_text.setReadOnly(True)
        right.addWidget(self.detail_text, 3)
        self.citations.currentIndexChanged.connect(self.evidence)
        self.target.textChanged.connect(self.edited)
        self.lock.toggled.connect(self.edited)

    def reset(self):
        self.cursor = self.snapshot = None
        self.readonly = True
        self.items = self.originals = self.states = []
        self.model.selected.clear()
        self.model.allowed.clear()
        self.model.groups.clear()
        self.model.reset([])
        with blocked(self.target), blocked(self.lock), blocked(self.search), blocked(self.filter):
            self.search.clear()
            self.filter.setCurrentIndex(0)
            self.target.setPlainText("")
            self.lock.setChecked(False)
        options(self.citations, {})
        for field in (self.reason, self.detail_text):
            field.setPlainText("")
        for field in (self.current, self.title, self.summary, self.message):
            field.setText("")

    def cells(self, key):
        i = key[0]
        p = self.items[i]
        return ("", approval.KINDS[p.kind], p.source, p.target or "待补充", self.states[i])

    def show_record(self, snapshot, record, can_undo, *, retain=False):
        self.snapshot = snapshot
        stale = snapshot.fingerprint != record["stats"].get("applied_to", record["fingerprint"])
        status = record["status"]
        applied = status == "applied"
        self.readonly = stale or applied
        incoming = proposals(record)
        keep = (
            retain
            and self.originals == incoming
            and (self.items != self.originals or bool(self.model.selected))
        )
        self.originals = incoming
        if not keep:
            self.items = list(incoming)
            self.cursor = None
            self.model.selected.clear()
        self.states = approval.flags(self.items, snapshot)
        for i, draft in enumerate(self.items):
            if draft != incoming[i]:
                self.states[i] = "已调整" if draft.target.strip() else "待补译名"
        if applied:
            self.states = ["已写入"] * len(self.items)
        self.model.allowed = set() if self.readonly else set(range(len(self.items)))
        self.model.groups = {}
        for i, p in enumerate(self.items):
            self.model.groups.setdefault(approval.key(p), set()).add(i)
        descriptions = {
            "running": "待恢复",
            "paused": "已暂停",
            "ready": "待审核" if self.items else "已检查",
            "failed": "未完成",
            "applied": "已写入",
        }
        self.state.setText("旧版本" if stale and not applied else descriptions[status])
        restyle(self.state, "danger" if status == "failed" else "good" if applied else "accent")
        stats = record["stats"]
        counters = [f"{record['done']}/{record['total']} 步", f"{stats.get('calls', 0)} 次请求"]
        tokens = stats.get("input_tokens", 0) + stats.get("output_tokens", 0)
        if tokens:
            counters.append(f"{tokens:,} tokens")
        if stats.get("audited"):
            counters.append(f"交叉复查 {stats['audited']} 项")
        if stats.get("filtered"):
            counters.append(f"已过滤或合并 {stats['filtered']} 条")
        if stats.get("skipped"):
            counters.append(f"跳过 {stats['skipped']} 行")
        self.summary.setText("  ·  ".join(counters))
        self.resume.setVisible(not self.readonly and status in ("paused", "failed", "running"))
        self.undo.setVisible(can_undo)
        self.follow.setVisible(applied and not stale)
        self.follow.setText("前往游戏接入" if self.owner.app.ws.game else "继续校对")
        self.apply.setVisible(not self.readonly)
        self.choose_new.setVisible(not self.readonly)
        self.deselect.setVisible(not self.readonly)
        self.target.setReadOnly(self.readonly)
        self.lock.setDisabled(self.readonly)
        self.pick.setVisible(not self.readonly)
        self.reset_value.setVisible(not self.readonly)
        self.locate.setVisible(not stale or applied and can_undo)
        self.citations.setEnabled(not stale or applied and can_undo)
        message = record["error"]
        if stale:
            message = "工程内容已变化，任务仅供查阅。请重新分析后再写入。"
            if keep:
                message += " 已保留本窗口的调整，可复制草稿。"
        elif applied:
            message = "仅显示已写入的建议。游戏文件未改动。"
            if self.owner.app.ws.game:
                message += " 术语和记忆需在「游戏接入」重新预览并写入配置。"
        self.message.setText(message)
        self.message.setVisible(bool(message))
        restyle(self.message, "note" if applied or status == "paused" and not stale else "warning")
        with blocked(self.search), blocked(self.filter):
            self.search.clear()
            self.filter.setCurrentIndex(0)
        self.refilter()

    def refilter(self, *_):
        keep = self.cursor
        query = self.search.text().strip().casefold()
        kind = self.filter.currentData()
        keys = []
        for i, p in enumerate(self.items):
            if kind == "chosen" and i not in self.model.selected:
                continue
            if kind == "audited" and not p.audit:
                continue
            if kind == "attention" and self.states[i] == "新增":
                continue
            if kind in approval.KINDS and p.kind != kind:
                continue
            if query and query not in (p.source + "\n" + p.target + "\n" + p.category).casefold():
                continue
            keys.append((i,))
        self.model.reset(keys)
        self.none.setText(
            "该筛选下没有建议" if self.items else "本轮没有可展示的建议。可调整任务描述或分析范围。"
        )
        self.none.setVisible(not keys)
        self.table.setVisible(bool(keys))
        self.detail.setVisible(bool(keys))
        if keys:
            self.table.selectRow(keys.index((keep,)) if (keep,) in keys else 0)
        self.focus_row()
        self.count()

    def focus_row(self, *_):
        row_index = self.table.currentIndex().row()
        self.cursor = None
        if row_index < 0 or row_index >= len(self.model.items):
            return
        self.cursor = i = self.model.items[row_index][0]
        p = self.items[i]
        self.title.setText(f"{approval.KINDS[p.kind]}  ·  {p.category or '建议'}")
        self.display_audit(i)
        self.confidence.setText(f"置信 {p.confidence:.0%}")
        self.confidence.setToolTip("模型或规则给出的参考值，不能替代人工确认")
        old = approval.existing(p, self.snapshot) if not self.readonly else ""
        raw = self.snapshot.terms.get(p.source)
        prefix = "现有锁定译名" if p.kind == "term" and isinstance(raw, list) and len(raw) == 3 else "现有"
        self.current.setText(f"{prefix}    {old}" if old else f"原文    {p.source}")
        self.current.setToolTip("\u2060" + self.current.text().replace("<", "‹"))
        with blocked(self.lock), blocked(self.target):
            self.lock.setVisible(p.kind == "term")
            self.lock.setChecked(p.lock)
            self.target.setPlainText(p.target)
        options(self.citations, {n: f"第 {n} 行" for n in p.evidence})
        self.evidence()
        self.count()

    def display_audit(self, i):
        p = self.items[i]
        audit = p.audit if p == self.originals[i] else None
        self.recheck.setVisible(not self.readonly and p.kind != "edit" and bool(p.target.strip()))
        self.recheck.setText("复查结果" if audit else "复查")
        self.recheck.setToolTip(
            "查看已保存的第二意见与依据，不调用模型" if audit else "调用模型重新核对选区内的证据"
        )
        if audit:
            state = {"keep": "支持原建议", "abstain": "证据不足", "revise": "有改写建议"}[audit.status]
            message = f"交叉复查 · {state}\n{audit.reason}\n\n提取理由\n{p.reason}"
        else:
            message = p.reason
        self.reason.setPlainText(message)

    def evidence(self, *_):
        n = self.citations.currentData()
        if not n or not self.citations.isEnabled():
            self.detail_text.setPlainText("原文版本已变化，请回到校对页查看最新内容。")
            return
        line = self.snapshot.line(n)
        speaker = f"{line.speaker}  ·  " if line.speaker else ""
        parts = [f"{speaker}场景 {line.scene}", line.source]
        if line.target:
            parts.append(line.target)
        self.detail_text.setPlainText("\n".join(parts))

    def edited(self, *_):
        i = self.cursor
        if i is None or self.readonly or i >= len(self.items):
            return
        target = self.target.toPlainText()
        self.items[i] = replace(self.items[i], target=target, lock=self.lock.isChecked())
        self.display_audit(i)
        if self.items[i] == self.originals[i]:
            self.states[i] = approval.flags(self.items, self.snapshot)[i]
        else:
            self.states[i] = "已调整" if target.strip() else "待补译名"
        if not target.strip():
            self.model.selected.discard(i)
        index = self.table.currentIndex().row()
        self.model.notify(index, index)
        self.count()

    def restore(self):
        if self.cursor is not None:
            self.items[self.cursor] = self.originals[self.cursor]
            self.focus_row()
            self.edited()

    def toggle(self):
        if self.cursor is None or self.readonly:
            return
        index = self.model.index(self.table.currentIndex().row(), 0)
        value = Qt.Unchecked if self.cursor in self.model.selected else Qt.Checked
        self.model.setData(index, value, Qt.CheckStateRole)

    def choose(self):
        self.model.selected.update(i for (i,) in self.model.items if self.states[i] == "新增")
        self.model.notify()
        self.count()

    def clear(self):
        self.model.selected.clear()
        self.model.notify()
        self.count()

    def count(self):
        count = len(self.model.selected)
        visible = sum(i in self.model.selected for (i,) in self.model.items)
        hidden = f"    其中 {count - visible} 条已筛掉" if count > visible else ""
        title = f"显示 {len(self.model.items)} / {len(self.items)} 条建议"
        if not self.readonly:
            title += f"    已勾选 {count} 条{hidden}"
        self.total.setText(title)
        self.apply.setEnabled(bool(count))
        self.apply.setText(f"写入所选  {count}")
        self.pick.setText("取消勾选" if self.cursor in self.model.selected else "勾选此条")

    def selected(self):
        return {i: self.items[i] for i in sorted(self.model.selected)}
