"""Compare one second opinion with a draft. Only the caller may change the draft."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QWidget

from .harness import mining, story
from .harness.adjudicate import Verdict
from .harness.types import Line, Proposal
from .icons import VIOLET
from .widgets import (
    box,
    button,
    choice,
    edit,
    field,
    image_icon,
    label,
    memo,
    panel,
    row,
)

_STATUS = {"keep": "建议保留", "revise": "建议调整", "abstain": "证据不足"}


def _readout(title, text="", placeholder=""):
    view = memo(placeholder)
    view.setAccessibleName(title)
    view.setReadOnly(True)
    view.setUndoRedoEnabled(False)
    view.setPlainText(text)
    return view


def _references(ids, lines):
    """Resolve ordered project IDs, never offsets in a filtered list."""
    if not isinstance(ids, tuple) or any(type(i) is not int or i < 1 for i in ids):
        return (), False
    if not ids:
        return (), True
    index = dict.fromkeys(ids)
    for line in lines:
        if type(line.id) is int and line.id in index:
            if index[line.id] is not None:
                return (), False
            index[line.id] = line
    found = tuple(line for line in index.values() if line is not None)
    return found, len(found) == len(ids)


class VerdictDialog(QDialog):
    def __init__(self, parent: QWidget, proposal: Proposal, verdict: Verdict, lines: tuple[Line, ...]):
        super().__init__(parent)
        self.setObjectName("canvas")
        self.setWindowTitle("二次复核")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        memory = proposal.kind == "memory"
        revision = verdict.status == "revise"
        self._refs, valid = _references(verdict.evidence, lines)
        original_refs, draft_valid = _references(proposal.evidence, lines)
        if not valid or not draft_valid or not original_refs:
            warning = "复核引用存在重复、无效或范围外的行号，请重新复核。"
        elif revision and not self._refs:
            warning = "本轮复核未引用原文，无法替换草稿。"
        elif type(verdict.scanned) is not int or not len(self._refs) <= verdict.scanned <= len(lines):
            warning = "核查条数与本次范围不符，请重新复核。"
        elif revision and not self._valid_target(proposal, verdict.target):
            warning = "备选内容无效或与草稿相同，无法替换。"
        else:
            warning = ""
        self._allowed = revision and not warning

        root = box(self, gap=12, margins=18)
        status = label(_STATUS.get(verdict.status, "无法判断"), "count")
        scanned = label(f"选区命中 {verdict.scanned} 条", "hint")
        root.addLayout(
            row(image_icon("shield", VIOLET, 22), label("二次复核", "headline"), status, None, scanned)
        )

        card, body = panel(margins=14, gap=10)
        root.addWidget(card, 3)
        self.source = edit()
        self.source.setAccessibleName("原词")
        self.source.setReadOnly(True)
        self.source.setText(proposal.source)
        self.source.setCursorPosition(0)
        body.addLayout(row(label("剧情锚词" if memory else "原词", "field"), self.source))
        self.current = _readout("当前建议", proposal.target, "草稿尚未填写")
        compare = row(gap=12)
        compare.addLayout(field("当前建议", self.current), 1)
        title = "备选记忆" if memory else "备选译名"
        self.alternative = None
        if revision:
            self.alternative = _readout(title, verdict.target, "未提供备选内容")
            compare.addLayout(field(title, self.alternative), 1)
        body.addLayout(compare, 1)
        self.reason = _readout("核查理由", verdict.reason, "未提供核查理由")
        body.addLayout(field("核查理由", self.reason), 1)

        sheet, evidence = panel(margins=14, gap=10)
        root.addWidget(sheet, 2)
        # An abstention may lack citations. Label the draft's original sources distinctly.
        self.evidence_title = label("复核依据", "section")
        if not verdict.evidence and original_refs:
            self.evidence_title.setText("草稿出处")
            self._refs = original_refs
        self.citations = choice()
        self.citations.setAccessibleName("复核引用行号")
        for line in self._refs:
            text = f"第 {line.id} 行  {line.speaker}".rstrip()
            self.citations.addItem(text + ("    ·    已确认" if line.checked else ""), line.id)
        self.before = button("", "back", tip="上一条依据")
        self.after = button("", "right", tip="下一条依据")
        self.position = label("", "hint")
        evidence.addLayout(
            row(
                image_icon("book", VIOLET),
                self.evidence_title,
                self.position,
                self.citations,
                self.before,
                self.after,
            )
        )
        self.original = _readout("证据原文", placeholder="本轮没有可查看的依据")
        self.translation = _readout("证据译文", placeholder="暂无译文" if self._refs else "")
        pair = row(gap=12)
        pair.addLayout(field("原文", self.original), 1)
        pair.addLayout(field("当前译文", self.translation), 1)
        evidence.addLayout(pair, 1)
        for widget in (self.citations, self.before, self.after):
            widget.setVisible(bool(self._refs))
        self.citations.currentIndexChanged.connect(self._show_reference)
        self.before.clicked.connect(
            lambda: self.citations.setCurrentIndex(self.citations.currentIndex() - 1)
        )
        self.after.clicked.connect(
            lambda: self.citations.setCurrentIndex(self.citations.currentIndex() + 1)
        )
        self._show_reference(self.citations.currentIndex())

        message = "替换只更新当前草稿，写入工程时仍需确认。" if revision else "关闭后保留当前草稿。"
        if revision and proposal.lock:
            message = "替换草稿会取消勾选「锁定译名」，写入工程前仍需确认。"
        self.notice = label(warning or message, "danger" if warning else "hint", wrap=True)
        self.cancel = button("关闭")
        self.cancel.clicked.connect(self.reject)
        self.retry_requested = False
        self.retry = button("补充疑点", "spark", tip="重新指定复查要求，确认后才会发送新的模型请求")
        self.retry.setVisible(proposal.audit is verdict)
        self.retry.clicked.connect(self._retry)
        self.replace = button("用此建议替换草稿", "edit", "primary")
        self.replace.setVisible(revision)
        self.replace.setEnabled(self._allowed)
        self.replace.clicked.connect(self.accept)
        footer = row(self.notice, self.retry, self.cancel, self.replace)
        footer.setStretch(0, 1)
        root.addLayout(footer)
        self.cancel.setFocus()
        available = self.screen().availableGeometry()
        self.resize(min(760, available.width() - 40), min(580, available.height() - 72))

    @staticmethod
    def _valid_target(proposal, target):
        if not isinstance(target, str) or not target.strip() or target.strip() == proposal.target.strip():
            return False
        if proposal.kind == "term":
            return mining._translation(proposal.source, target)
        return proposal.kind == "memory" and story._valid_note(proposal.source, target)

    def _show_reference(self, index):
        count = len(self._refs)
        line = self._refs[index] if 0 <= index < count else None
        self.position.setText(f"{index + 1} / {count}" if line else "无引用")
        self.before.setEnabled(index > 0)
        self.after.setEnabled(0 <= index < count - 1)
        self.original.setPlainText(line.source if line else "")
        self.translation.setPlainText(line.target if line else "")

    def _retry(self):
        self.retry_requested = True
        self.reject()

    def done(self, result):
        # Neither the default dialog action nor a programmatic accept chooses a replacement.
        if result == QDialog.Accepted and not (
            self._allowed and self.sender() is self.replace and self.replace.isEnabled()
        ):
            result = QDialog.Rejected
        super().done(result)
