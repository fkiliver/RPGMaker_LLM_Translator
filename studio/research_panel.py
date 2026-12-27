"""Read-only project questions. Only the host can run a query or navigate the editor."""

from collections import deque

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSizePolicy, QStackedWidget, QWidget

from .harness.research import Answer
from .harness.types import Line
from .icons import VIOLET
from .widgets import (
    Segment,
    box,
    button,
    choice,
    edit,
    image_icon,
    label,
    memo,
    options,
    panel,
    row,
)


def _output(title, placeholder=""):
    view = memo(placeholder)
    view.setReadOnly(True)
    view.setUndoRedoEnabled(False)
    view.setAccessibleName(title)
    return view


class ResearchPanel(QWidget):
    asked = Signal(str)
    jump = Signal(int)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._turns = deque(maxlen=3)
        card, body = panel((14, 12, 14, 12), 8)
        box(self).addWidget(card)

        self.title = label("", "section")
        self.recent = choice()
        self.recent.setAccessibleName("查看最近三轮问答")
        self.recent.currentIndexChanged.connect(self._show_turn)
        self.mode = label("", "tag")
        self.clear = button("清空问答", "trash", "flat")
        self.clear.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.clear.clicked.connect(self.reset)
        body.addLayout(row(image_icon("history", VIOLET), self.title, self.recent, self.mode, self.clear))

        self.pages = QStackedWidget()
        body.addWidget(self.pages, 1)
        welcome, intro = panel((16, 10, 16, 10), 6, "quiet")
        self.pages.addWidget(welcome)
        intro.addStretch()
        intro.addWidget(label("点击示例，替换选中的关键词或行号，再按回车提问。", "hint", wrap=True))
        self.examples = []
        for glyph, question, keyword, kind in (
            ("book", "「ミカ」说了什么？", "ミカ", "人物对白"),
            ("search", "「星の鍵」在哪里出现过？", "星の鍵", "关键词"),
            ("history", "第 3 行的上下文是什么？", "3", "前后文"),
        ):
            item = button(question, glyph, "switch")
            item.clicked.connect(lambda _=False, q=question, k=keyword: self._fill(q, k))
            self.examples.append(item)
            tag = label(kind, "tag")
            tag.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            intro.addLayout(row(item, tag))
        intro.addStretch()

        response = QWidget()
        self.pages.addWidget(response)
        content = box(response, gap=12, horizontal=True)
        self.answer = _output("回答")
        content.addWidget(self.answer, 6)
        inspector = box(gap=6)
        content.addLayout(inspector, 5)
        self.tabs = Segment({"evidence": "原文依据", "trace": "检索过程"})
        self.tabs.changed.connect(self._show_tab)
        inspector.addLayout(row(self.tabs, None))
        self.details = QStackedWidget()
        inspector.addWidget(self.details, 1)
        self.evidence = QWidget()
        self.details.addWidget(self.evidence)
        refs = box(self.evidence, gap=6)
        self.citations = choice()
        self.citations.setAccessibleName("工程行号和说话人")
        self.citations.currentIndexChanged.connect(self._show_line)
        self.locate = button("定位原文", "arrow", "mini")
        self.locate.clicked.connect(self._jump)
        refs.addLayout(row(self.citations, self.locate))
        self.source = _output("证据原文")
        self.target = _output("证据译文", "尚无译文")
        refs.addLayout(row(label("原文", "hint"), self.source), 1)
        refs.addLayout(row(label("译文", "hint"), self.target), 1)
        self.trace = _output("检索过程", "本轮没有检索记录")
        self.details.addWidget(self.trace)
        self.empty = label("本轮没有可定位的原文。", "hint", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.details.addWidget(self.empty)

        self.error = label("", "danger", wrap=True)
        self.error.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(self.error)
        self.question = edit("输入人名、译名、问题或行号，按回车提问", search=True)
        self.question.setAccessibleName("工程问题")
        self.question.textChanged.connect(self._update)
        self.question.textEdited.connect(self._dismiss_error)
        self.question.returnPressed.connect(self._submit)
        self.send = button("提问", "arrow", "primary")
        self.send.clicked.connect(self._submit)
        body.addLayout(row(self.question, self.send))
        body.addWidget(
            label(
                "本地检索只查所选范围。启用模型后，最多进行 4 步只读分析。\n"
                "模型会收到问题、最多两轮问答片段、选区内的相关原文、译文、说话人摘录，以及匹配的术语和剧情记忆。",
                "hint",
                wrap=True,
            )
        )
        self.reset()

    def reset(self):
        self._turns.clear()
        options(self.recent, {})
        options(self.citations, {})
        for view in (self.answer, self.source, self.target, self.trace):
            view.setPlainText("")
        self.title.setText("从工程文本里找答案")
        self.mode.clear()
        self.mode.hide()
        self.recent.hide()
        self.tabs.buttons["evidence"].setText("原文依据")
        self._show_tab("evidence")
        self.pages.setCurrentIndex(0)
        self.send.setText("提问")
        self._dismiss_error()
        self.busy(False)
        self.question.setText("")  # Reset the undo buffer when changing projects.

    def busy(self, active: bool):
        self._busy = active
        self.question.setEnabled(not active)
        for item in self.examples:
            item.setEnabled(not active)
        self._update()

    def history(self) -> tuple[tuple[str, str], ...]:
        return tuple((question, answer.text) for question, answer, _ in self._turns)

    def reply(self, question: str, answer: Answer, lines: tuple[Line, ...]):
        # Keep only cited rows. Never treat an ID as a position in the filtered selection.
        ids = dict.fromkeys(i for i in answer.evidence if type(i) is int and 0 < i <= 2**31 - 1)
        lookup = {line.id: line for line in lines if line.id in ids}
        refs = tuple(lookup[i] for i in ids if i in lookup)
        self._turns.append((question, answer, refs))
        self.title.setText("最近问答")
        self.recent.show()
        self.mode.show()
        self.pages.setCurrentIndex(1)
        options(self.recent, {i: q for i, (q, _, _) in enumerate(self._turns)}, len(self._turns) - 1)
        self._show_turn()
        self._dismiss_error()
        self.question.setText("")
        self.send.setText("追问")
        self.busy(False)
        self.question.setFocus()

    def failed(self, message: str):
        self.error.setText(message)
        self.error.setVisible(bool(message))
        self.busy(False)
        self.question.setFocus()

    def _dismiss_error(self):
        self.error.clear()
        self.error.hide()

    def _fill(self, question, keyword):
        self._dismiss_error()
        self.question.setText(question)
        self.question.setFocus()
        self.question.setSelection(question.index(keyword), len(keyword))

    def _update(self):
        pending = bool(self.question.text().strip())
        self.send.setEnabled(not self._busy and pending)
        self.clear.setEnabled(not self._busy and bool(self._turns or pending or self.error.text()))
        self.locate.setEnabled(not self._busy and self.citations.currentIndex() >= 0)

    def _submit(self):
        if not self.send.isEnabled():
            return
        question = self.question.text().strip()
        if len(question) > 1200:
            self.failed("请将问题精简到 1200 个字符以内。")
            return
        self._dismiss_error()
        self.asked.emit(question)

    def _show_turn(self):
        _, answer, refs = self._turns[self.recent.currentIndex()]
        self.mode.setText("模型回答" if answer.model else "本地检索")
        self.answer.setPlainText(answer.text)
        self.trace.setPlainText("\n\n".join(answer.trace))
        self.tabs.buttons["evidence"].setText(f"原文依据  {len(refs)}")
        options(self.citations, {line.id: f"第 {line.id} 行  {line.speaker}".rstrip() for line in refs})
        self._show_line()
        self._show_tab("evidence" if refs else "trace")

    def _show_tab(self, key):
        self.tabs.select(key)
        evidence = self.evidence if self.citations.count() else self.empty
        self.details.setCurrentWidget(self.trace if key == "trace" else evidence)

    def _show_line(self):
        refs = self._turns[self.recent.currentIndex()][2]
        index = self.citations.currentIndex()
        line = refs[index] if 0 <= index < len(refs) else None
        self.source.setPlainText(line.source if line else "")
        self.target.setPlainText(line.target if line else "")
        self._update()

    def _jump(self):
        if self.locate.isEnabled():
            self.jump.emit(self.citations.currentData())
