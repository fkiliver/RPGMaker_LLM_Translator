"""Synthetic, offscreen checks for project questions and their source references."""

import sys
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit
from support import Isolated

from studio.harness.research import Answer, research
from studio.harness.types import Line
from studio.research_panel import ResearchPanel
from studio.widgets import style

LINES = (
    Line(3, "見つけた？", "找到了吗？", "ミカ"),
    Line(14, "星の鍵は井戸の下よ。", "星之钥在井底。", "ミカ"),
    Line(28, "分からない。"),
)
ANSWER = Answer("星之钥在井底。", (14, 3), ("查找星の鍵。", "核对了两条原文。"), True)


class ResearchPanelTests(Isolated):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        style(cls.app)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        super().setUp()
        self.errors = []
        self.enterContext(patch.object(sys, "excepthook", lambda k, v, tb: self.errors.append((k, v))))
        self.panel = panel = ResearchPanel(None)
        self.addCleanup(self.finish)
        panel.setAttribute(Qt.WA_DontShowOnScreen)
        panel.resize(760, 390)
        panel.show()
        self.questions, self.jumps = [], []
        panel.asked.connect(self.questions.append)
        panel.jump.connect(self.jumps.append)
        self.app.processEvents()

    def finish(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()
        self.assertFalse(self.errors)

    def test_examples_are_editable_and_work_with_the_local_index(self):
        p = self.panel
        self.assertFalse(p.send.isEnabled())
        self.assertFalse(p.clear.isEnabled())
        self.assertEqual(p.history(), ())
        self.assertEqual(len(p.examples), 3)
        for item, key in zip(p.examples, ("ミカ", "星の鍵", "3")):
            with self.subTest(key=key):
                QTest.mouseClick(item, Qt.LeftButton)
                self.assertEqual(p.question.selectedText(), key)
                self.assertEqual(p.question.text(), item.text())
                self.assertTrue(research(item.text(), LINES, {}, {}).evidence)
        self.assertFalse(self.questions)
        p.question.insert("14")
        QTest.keyClick(p.question, Qt.Key_Return)
        self.assertEqual(self.questions, ["第 14 行的上下文是什么？"])
        self.assertEqual(p.history(), ())

    def test_local_question_and_model_follow_up_with_real_research_engine(self):
        p = self.panel
        lines = (Line(2, "鍵はどこ？"), LINES[0], Line(4, "分からない。"))
        p.examples[2].click()
        p.send.click()
        question = self.questions.pop()
        p.reply(question, research(question, lines, {}, {}), lines)
        self.assertEqual(p.citations.count(), 3)
        self.assertEqual(p.mode.text(), "本地检索")

        def ask(task, prompt, payload):
            self.assertEqual(task, "research")
            self.assertEqual(payload["history"][0]["question"], question)
            self.assertIn(3, [line["id"] for line in payload["lines"]])
            return {"action": "answer", "query": "", "ids": [3], "answer": "第 3 行是美嘉的台词。"}

        p.question.setText("第 3 行是谁说的？")
        p.send.click()
        follow_up = self.questions.pop()
        p.reply(follow_up, research(follow_up, lines, {}, {}, ask, history=p.history()), lines)
        self.assertEqual(p.mode.text(), "模型回答")
        self.assertEqual(p.answer.toPlainText(), "第 3 行是美嘉的台词。")
        p.locate.click()
        self.assertEqual(self.jumps, [3])
        self.assertEqual(len(p.history()), 2)

    def test_input_busy_and_retry(self):
        p = self.panel
        p.question.setText("  ")
        QTest.keyClick(p.question, Qt.Key_Return)
        self.assertFalse(self.questions)
        p.question.setText("字" * 1201)
        p.send.click()
        self.assertFalse(self.questions)
        self.assertIn("1200", p.error.text())
        p.question.setText("  星の鍵  ")
        p.send.click()
        self.assertTrue(p.error.isHidden())
        p.busy(True)
        self.assertFalse(p.question.isEnabled())
        self.assertFalse(p.clear.isEnabled())
        p.send.click()
        p.examples[0].click()
        self.assertEqual(self.questions, ["星の鍵"])
        self.assertEqual(p.question.text(), "  星の鍵  ")
        p.failed("模型请求已停止。")
        self.assertTrue(p.question.isEnabled())
        self.assertTrue(p.error.isVisible())
        self.assertEqual(p.history(), ())
        p.send.click()
        self.assertEqual(self.questions, ["星の鍵", "星の鍵"])
        p.reply("星の鍵", ANSWER, LINES)
        self.assertTrue(p.error.isHidden())
        self.assertFalse(p.question.text())
        self.assertEqual(p.send.text(), "追问")

    def test_jump_uses_confirmed_project_ids_and_preserves_citation_order(self):
        p = self.panel
        p.reply("在哪里？", ANSWER, LINES)
        self.assertEqual(p.mode.text(), "模型回答")
        self.assertEqual(p.answer.toPlainText(), ANSWER.text)
        self.assertEqual(p.source.toPlainText(), LINES[1].source)
        self.assertEqual(p.target.toPlainText(), LINES[1].target)
        self.assertEqual(p.citations.count(), 2)
        self.assertEqual(p.citations.currentData(), 14)
        self.assertIn("ミカ", p.citations.currentText())
        QTest.mouseClick(p.locate, Qt.LeftButton)
        p.citations.setCurrentIndex(1)
        self.assertEqual(p.source.toPlainText(), LINES[0].source)
        self.assertEqual(p.target.toPlainText(), LINES[0].target)
        p.busy(True)
        p.locate.click()
        self.assertEqual(self.jumps, [14])
        p.busy(False)
        p.locate.click()
        self.assertEqual(self.jumps, [14, 3])
        p.tabs.buttons["trace"].click()
        self.assertTrue(p.trace.isVisible())
        self.assertEqual(p.trace.toPlainText(), "\n\n".join(ANSWER.trace))
        p.tabs.buttons["evidence"].click()
        self.assertTrue(p.locate.isVisible())
        self.assertEqual(p.citations.currentData(), 3)

    def test_missing_or_stale_citations_never_reuse_the_previous_line(self):
        p = self.panel
        p.reply("第一次", ANSWER, LINES)
        p.reply("第二次", Answer("第 3 行", (0, -1, True, 28, 28, 777), (), False), LINES)
        self.assertEqual(p.citations.count(), 1)
        self.assertEqual(p.source.toPlainText(), LINES[2].source)
        self.assertFalse(p.target.toPlainText())
        self.assertEqual(p.mode.text(), "本地检索")
        p.locate.click()
        p.reply("没有命中", Answer("第 14 行", (14,), ("没有找到。",), False), LINES[:1])
        self.assertFalse(p.citations.count())
        self.assertFalse(p.source.toPlainText())
        self.assertFalse(p.target.toPlainText())
        self.assertTrue(p.trace.isVisible())
        p.tabs.buttons["evidence"].click()
        self.assertTrue(p.empty.isVisible())
        p.locate.click()
        self.assertEqual(self.jumps, [28])

    def test_three_turn_history_is_chronological_and_clear_erases_hidden_content(self):
        p = self.panel
        for i in range(4):
            p.reply(
                f"问题{i}", Answer(f"回答{i}", (3 if i % 2 else 14,), (f"过程{i}",), bool(i % 2)), LINES
            )
        expected = tuple((f"问题{i}", f"回答{i}") for i in range(1, 4))
        self.assertEqual(p.recent.count(), 3)
        self.assertEqual(p.history(), expected)
        p.recent.setCurrentIndex(1)
        self.assertEqual(p.answer.toPlainText(), "回答2")
        self.assertEqual(p.trace.toPlainText(), "过程2")
        self.assertEqual(p.citations.currentData(), 14)
        self.assertEqual(p.history(), expected)
        p.question.setText("继续问")
        p.failed("本轮失败")
        self.assertEqual(p.history(), expected)
        p.clear.click()
        self.assertEqual(p.history(), ())
        self.assertFalse(p.recent.count())
        self.assertFalse(p.citations.count())
        self.assertFalse(p.question.isUndoAvailable())
        self.assertFalse(p.question.text())
        self.assertFalse(p.error.text())
        self.assertTrue(p.examples[0].isVisible())
        self.assertTrue(all(not v.toPlainText() for v in p.findChildren(QPlainTextEdit)))

    def test_all_untrusted_text_is_plain(self):
        p = self.panel
        text = '<a href="file:///example">click</a><img src="example.png">'
        p.reply(text, Answer(text, (88,), (text,), True), (Line(88, text, text, text),))
        p.failed(text)
        self.assertEqual(p.error.text(), text)
        self.assertEqual(p.error.textFormat(), Qt.PlainText)
        self.assertEqual(p.recent.currentText(), text)
        self.assertIn(text, p.citations.currentText())
        for widget in (p.answer, p.source, p.target, p.trace):
            self.assertTrue(widget.isReadOnly())
            self.assertEqual(widget.toPlainText(), text)
        self.assertTrue(all(not w.openExternalLinks() for w in p.findChildren(QLabel)))
        self.assertFalse(self.jumps)
        self.assertFalse(self.questions)

    def test_compact_layout_with_long_text(self):
        p = self.panel
        for state in ("welcome", "reply", "failure"):
            with self.subTest(state=state):
                if state == "reply":
                    text = "很长的工程文本" * 200
                    p.reply(text, Answer(text, (3,), (text,), True), (Line(3, text, text, text),))
                elif state == "failure":
                    p.failed("已停止检索。")
                self.app.processEvents()
                self.assertLessEqual(p.minimumSizeHint().width(), 760)
                self.assertLessEqual(p.minimumSizeHint().height(), 390)
                self.assertLessEqual(p.width(), 760)
                self.assertLessEqual(p.height(), 390)
                self.assertGreater(p.question.width(), 200)
                self.assertGreaterEqual(p.question.height(), 26)
                self.assertTrue(p.send.isVisible())
