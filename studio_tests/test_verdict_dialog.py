"""Offscreen checks for a second opinion. No real project or service is involved."""

import sys
from dataclasses import replace
from functools import partial
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPlainTextEdit
from support import Isolated

from studio.harness.adjudicate import Verdict, check
from studio.harness.types import Line, Proposal
from studio.verdict_dialog import VerdictDialog
from studio.widgets import style

LINES = (
    Line(7, "ミカ「星の鍵は井戸の下よ。」", "美嘉「星之钥在井底。」", "ミカ"),
    Line(14, "ミカ", "美嘉", checked=True),
    Line(23, "別人の話。"),
)
DRAFT = Proposal("term", "ミカ", "米卡", "本地提取", (7,), "人物")
REVISE = Verdict("revise", "美嘉", "第 14 行已有确认过的译名。", (14, 7), 2)


class VerdictDialogTests(Isolated):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        style(cls.app)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        super().setUp()
        self.errors = []
        self.enterContext(patch.object(sys, "excepthook", lambda k, v, tb: self.errors.append((k, v))))
        self.addCleanup(lambda: self.assertFalse(self.errors))

    def dialog(self, proposal=DRAFT, verdict=REVISE, lines=LINES):
        widget = VerdictDialog(None, proposal, verdict, lines)
        widget.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(widget.deleteLater)
        self.addCleanup(widget.close)
        return widget

    def modal(self, dialog, action):
        def interact():
            try:
                action()
            finally:
                if dialog.isVisible():
                    dialog.reject()

        QTimer.singleShot(0, interact)
        return dialog.exec()

    def test_cached_review_can_request_a_follow_up_without_accepting_a_revision(self):
        cached = self.dialog(proposal=replace(DRAFT, audit=REVISE))
        cached.resize(660, 510)
        self.assertEqual(self.modal(cached, cached.retry.click), QDialog.Rejected)
        self.assertTrue(cached.retry_requested)
        fresh = self.dialog()
        self.assertTrue(fresh.retry.isHidden())
        self.assertFalse(fresh.retry_requested)

    def test_only_explicit_replacement_accepts_and_never_changes_input(self):
        ask = Mock(
            return_value={
                "status": "revise",
                "target": "美嘉",
                "reason": REVISE.reason,
                "evidence": [14],
            }
        )
        verdict = check(DRAFT, LINES, {}, {}, ask)
        ask.assert_called_once()
        dialog = self.dialog(verdict=verdict)
        self.assertEqual(dialog.source.text(), DRAFT.source)
        self.assertEqual(dialog.current.toPlainText(), DRAFT.target)
        self.assertEqual(dialog.alternative.toPlainText(), verdict.target)
        self.assertEqual(dialog.reason.toPlainText(), verdict.reason)
        self.assertEqual(dialog.replace.text(), "用此建议替换草稿")
        self.assertFalse(dialog.replace.isDefault())
        self.assertTrue(dialog.replace.isEnabled())
        self.assertEqual(
            self.modal(dialog, lambda: QTest.mouseClick(dialog.replace, Qt.LeftButton)), QDialog.Accepted
        )
        self.assertEqual(DRAFT.target, "米卡")
        self.assertEqual(LINES[1].target, "美嘉")
        ask.assert_called_once()

    def test_cancel_close_enter_and_direct_accept_are_not_consent(self):
        for action in (
            lambda d: d.cancel.click(),
            lambda d: d.close(),
            lambda d: d.accept(),
            lambda d: d.done(QDialog.Accepted),
            lambda d: QTest.keyClick(d, Qt.Key_Escape),
            lambda d: QTest.keyClick(d, Qt.Key_Return),
        ):
            d = self.dialog()
            with self.subTest(action=action):
                self.assertEqual(self.modal(d, partial(action, d)), QDialog.Rejected)

    def test_locked_draft_explains_the_effect_of_replacement(self):
        locked = replace(DRAFT, lock=True)
        d = self.dialog(locked)
        self.assertIn("取消勾选「锁定译名」", d.notice.text())
        self.assertEqual(self.modal(d, d.cancel.click), QDialog.Rejected)
        self.assertTrue(locked.lock)

    def test_keep_and_abstain_are_read_only(self):
        for verdict in (
            Verdict("keep", "米卡", "原建议符合当前词表。", (7,), 2),
            Verdict("abstain", "", "无法判断。", (), 2),
            Verdict("unknown", "美嘉", "无法判断。", (14,), 2),
        ):
            with self.subTest(status=verdict.status):
                d = self.dialog(verdict=verdict)
                self.assertFalse(d.replace.isEnabled())
                self.assertTrue(d.replace.isHidden())
                if not verdict.evidence:
                    self.assertEqual(d.evidence_title.text(), "草稿出处")
                    self.assertEqual(d.citations.currentData(), 7)
                self.assertEqual(self.modal(d, d.replace.click), QDialog.Rejected)

    def test_citations_resolve_scoped_ids_in_evidence_order(self):
        d = self.dialog()
        d.show()
        self.app.processEvents()
        self.assertEqual(d.citations.count(), 2)
        self.assertEqual(d.citations.currentData(), 14)
        self.assertIn("已确认", d.citations.currentText())
        self.assertEqual(d.original.toPlainText(), LINES[1].source)
        self.assertEqual(d.translation.toPlainText(), LINES[1].target)
        self.assertFalse(d.before.isEnabled())
        d.after.click()
        self.assertEqual(d.citations.currentData(), 7)
        self.assertIn("ミカ", d.citations.currentText())
        self.assertEqual(d.original.toPlainText(), LINES[0].source)
        self.assertEqual(d.translation.toPlainText(), LINES[0].target)
        self.assertFalse(d.after.isEnabled())
        d.before.click()
        self.assertEqual(d.citations.currentData(), 14)
        self.assertEqual(d.position.text(), "1 / 2")

    def test_invalid_or_out_of_scope_evidence_cannot_be_accepted(self):
        for proposal, verdict, lines in (
            (DRAFT, replace(REVISE, evidence=()), LINES),
            (DRAFT, replace(REVISE, evidence=(1,)), LINES),
            (DRAFT, replace(REVISE, evidence=(14, 888)), LINES),
            (DRAFT, replace(REVISE, evidence=(14, 14)), LINES),
            (DRAFT, replace(REVISE, evidence=(True,)), LINES + (Line(1, "ミカ"),)),
            (DRAFT, replace(REVISE, evidence=(-1,)), LINES),
            (DRAFT, replace(REVISE, scanned=1), LINES),
            (DRAFT, replace(REVISE, scanned=5), LINES),
            (DRAFT, REVISE, LINES + (Line(7, "別の原文"),)),
            (DRAFT, REVISE, ()),
            (replace(DRAFT, evidence=(777,)), REVISE, LINES),
            (replace(DRAFT, kind="edit"), REVISE, LINES),
        ):
            with self.subTest(proposal=proposal, verdict=verdict, lines=lines):
                d = self.dialog(proposal, verdict, lines)
                self.assertFalse(d.replace.isEnabled())
                self.assertEqual(d.notice.objectName(), "danger")
                d.replace.setEnabled(True)
                self.assertEqual(self.modal(d, d.replace.click), QDialog.Rejected)

    def test_memory_comparison_and_length_bounds(self):
        proposal = replace(DRAFT, kind="memory", target="ミカ说钥匙在桥下。")
        verdict = replace(REVISE, target="ミカ说「星の鍵」在井底。", evidence=(7,))
        d = self.dialog(proposal, verdict)
        self.assertEqual(d.alternative.accessibleName(), "备选记忆")
        self.assertEqual(self.modal(d, d.replace.click), QDialog.Accepted)
        for draft, target in (
            (proposal, "字" * 129),
            (proposal, "𠀀" * 65),
            (DRAFT, "字" * 33),
            (DRAFT, "  "),
            (DRAFT, DRAFT.target),
            (DRAFT, "美嘉\n米卡"),
        ):
            with self.subTest(target=target):
                d = self.dialog(draft, replace(verdict, target=target))
                self.assertFalse(d.replace.isEnabled())

    def test_untrusted_text_is_noninteractive_and_long_values_fit(self):
        text = '<img src="file:///example.png"><a href="https://example.org">链接</a>' * 8
        proposal = replace(DRAFT, source=text, target=text)
        verdict = replace(REVISE, target="<b>新译名</b>", reason=text)
        lines = (Line(7, text, text, text), Line(14, text, text, text))
        d = self.dialog(proposal, verdict, lines)
        d.resize(660, 510)
        d.show()
        self.app.processEvents()
        self.assertTrue(d.source.isReadOnly())
        self.assertEqual(d.source.text(), text)
        self.assertEqual(d.alternative.toPlainText(), verdict.target)
        self.assertIn(text, d.citations.currentText())
        for widget in (d.current, d.reason, d.original, d.translation):
            self.assertEqual(widget.toPlainText(), text)
        self.assertTrue(all(view.isReadOnly() for view in d.findChildren(QPlainTextEdit)))
        self.assertTrue(all(not item.openExternalLinks() for item in d.findChildren(QLabel)))
        self.assertFalse(d.replace.isEnabled())
        self.assertLessEqual(d.width(), 660)
        self.assertLessEqual(d.height(), 510)
