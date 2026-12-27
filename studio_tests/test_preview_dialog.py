"""Offline step preview with synthetic snapshots and the native Qt event loop."""

import json
import sys
import time
from copy import deepcopy
from dataclasses import replace
from threading import Event, get_ident
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QEvent, QRect, Qt, QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from support import Isolated

from studio.harness import runner
from studio.harness.project import Snapshot
from studio.harness.types import Line
from studio.preview_dialog import PreviewDialog
from studio.widgets import style


def sample(*lines):
    return Snapshot("private-scope", "private-fingerprint", "rpg", lines, {}, {"ミカ": "美嘉是店主。"})


class PreviewTests(Isolated):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        style(cls.app)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        super().setUp()
        self.errors = []
        self.enterContext(patch.object(sys, "excepthook", lambda k, v, tb: self.errors.append(v)))
        self.unused = [
            self.enterContext(patch(name, side_effect=AssertionError("preview must remain offline")))
            for name in (
                "studio.harness.runner.execute",
                "studio.harness.provider.Provider.__call__",
                "studio.harness.store.Store.__init__",
                "Mtool.translator._request",
                "socket.create_connection",
            )
        ]
        self.snapshot = sample(
            Line(1, "ミカ「師匠！」", "美嘉「老师！」", "ミカ", 1, issues=("语气",)),
            Line(2, "選択外", "UNSELECTED", scene=1),
            Line(3, "リオ「やあ」", "里奥「嗨」", "リオ", 1),
            Line(4, "ミカ「お帰り」", "美嘉「欢迎回来」", "ミカ", 2, issues=("称谓",)),
            Line(5, "   ", scene=2),
            Line(6, "ミカ「待って！」", "美嘉「等等！」", "ミカ", 2, issues=("语气",)),
        )
        self.request = runner.Request(
            skills=("terms", "story", "review"),
            instruction="优先沿用统一用词。",
            mode="model",
            batch=3,
            max_batches=2,
            scope_mode="visible",
            ids=(6, 4, 1, 3, 3, 5),
        )
        self.addCleanup(self.finish)

    def finish(self):
        self.assertTrue(QThreadPool.globalInstance().waitForDone(3000))
        self.app.processEvents()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.errors, [])
        for unused in self.unused:
            unused.assert_not_called()
        self.assertFalse((self.home / "SakuraRPGTools").exists())

    def dialog(self, snapshot=None, request=None):
        dialog = PreviewDialog(None, snapshot or self.snapshot, request or self.request)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.show()
        self.app.processEvents()
        return dialog

    def wait(self, condition):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            self.app.processEvents()
            if condition():
                return
            if self.errors:
                raise self.errors.pop()
            time.sleep(0.005)
        self.fail(f"Timed out, Qt errors: {self.errors}")

    def test_exact_sparse_ids_and_identical_model_messages_without_writes(self):
        original = deepcopy(self.snapshot)
        d = self.dialog()
        self.wait(lambda: d.data is not None)
        self.assertEqual(d.step.maximum(), 6)
        self.assertEqual(d.step.value(), 1)
        self.assertEqual(d.lines.text(), "1、3–4")
        self.assertEqual(d.line_count.text(), "3 行")
        self.assertEqual(d.skill.text(), "提取术语")
        self.assertIn("校对页筛选结果", d.scope.text())
        self.assertIn("选中 5 行", d.scope.text())
        self.assertIn("跳过 1 行", d.scope.text())
        self.assertIn("每轮最多 2 步", d.budget.text())
        self.assertIn("格式协商和重试另计", d.budget.text())
        self.assertTrue(d.text.isReadOnly())
        self.assertTrue(d.lines.isReadOnly())
        self.assertFalse(d.prev.isEnabled())
        actual = d.text.toPlainText()
        self.assertNotIn("UNSELECTED", actual)
        self.assertNotIn("private-", actual)
        self.assertEqual([row["id"] for row in json.loads(actual)["lines"]], [1, 3, 4])
        self.assertEqual(json.loads(actual)["approved_notes"], self.snapshot.notes)
        d.text.selectAll()
        self.assertTrue(d.copy.isEnabled())
        d.tabs.buttons["system"].click()
        self.assertFalse(d.copy.isEnabled())
        self.assertIn(self.request.instruction, d.text.toPlainText())
        expected = runner.preview(self.snapshot, self.request, d.plan.steps[0])
        self.assertEqual(expected["system"], d.text.toPlainText())
        self.assertEqual(expected["user"], actual)
        d.next.click()
        self.wait(lambda: d.data is not None)
        self.assertEqual(d.lines.text(), "6")
        d.prev.click()
        self.wait(lambda: d.data is not None)
        self.assertEqual(d.lines.text(), "1、3–4")
        d.close_button.click()
        self.assertFalse(d.isVisible())
        self.assertEqual(self.snapshot, original)

    def test_scope_intersection_and_local_output(self):
        request = replace(self.request, mode="local", scope_mode="range", start=1, end=6, focus="issues")
        d = self.dialog(request=request)
        self.wait(lambda: d.data is not None)
        self.assertIn("第 1 至 6 行", d.scope.text())
        self.assertIn("有质量提示", d.scope.text())
        self.assertIn("不调用模型", d.budget.text())
        self.assertEqual(d.lines.text(), "1、4、6")
        self.assertEqual(d.data["kind"], "local")
        self.assertIsInstance(json.loads(d.text.toPlainText()), list)
        d.tabs.buttons["system"].click()
        self.assertEqual(d.text.toPlainText(), d.data["system"])

    def test_specialist_names_only_and_no_candidate_step(self):
        snapshot = sample(Line(1, "ミカ「見つけた」", speaker="ミカ"), Line(2, "こんにちは"))
        d = self.dialog(snapshot, runner.Request(mode="sakura", batch=1))
        self.wait(lambda: d.data is not None)
        self.assertEqual(d.data["kind"], "sakura")
        self.assertEqual(d.text.toPlainText(), "ミカ")
        d.next.click()
        self.wait(lambda: d.data is not None)
        self.assertEqual(d.data["kind"], "skip")
        self.assertIn("无需请求", d.kind.text())
        self.assertNotIn("こんにちは", d.text.toPlainText())
        self.assertFalse(d.next.isEnabled())

    def test_large_schedule_only_builds_requested_steps_and_keeps_plain_text(self):
        main = get_ident()
        threads, calls = [], []
        schedule = runner.schedule

        def plan(snapshot, request):
            threads.append(get_ident())
            return schedule(snapshot, request)

        def preview(_snapshot, _request, step):
            threads.append(get_ident())
            calls.append((step.skill, step.lines[0].id))
            return {"kind": "model", "user": "<b>plain text</b>", "system": "fixed"}

        count = 20_000
        snapshot = sample(*(Line(i, "朝", "早上") for i in range(1, count + 1)))
        request = replace(self.request, batch=1, scope_mode="all", ids=())
        with patch.object(runner, "schedule", plan), patch.object(runner, "preview", preview):
            d = self.dialog(snapshot, request)
            self.wait(lambda: d.data is not None)
            total = count * 3
            self.assertEqual(d.step.maximum(), total)
            self.assertIsInstance(d.model.items, range)
            self.assertEqual(d.model.rowCount(), total)
            self.assertEqual(d.text.toPlainText(), "<b>plain text</b>")
            d.tabs.buttons["system"].click()
            self.assertEqual(d.text.toPlainText(), "fixed")
            d.tabs.buttons["steps"].click()
            d.table.selectRow(total - 1)
            self.assertEqual(d.step.value(), total)
            self.assertEqual(d.lines.text(), str(count))
            self.assertEqual(d.skill.text(), "校对译文")
            self.assertEqual(d.round.text(), "第 30,000 轮")
            self.assertEqual(calls, [("terms", 1)])
            QTest.keyClick(d.table, Qt.Key_Return)
            self.wait(lambda: d.data is not None)
            self.assertEqual(d.tabs.value, "user")
            self.assertEqual(calls, [("terms", 1), ("review", count)])
            self.assertNotIn(main, threads)

    def test_coalesces_rapid_navigation_without_showing_stale_results(self):
        entered, release = Event(), Event()
        calls = []

        def preview(_snapshot, _request, step):
            calls.append(step.skill)
            if len(calls) == 1:
                entered.set()
                release.wait(3)
            return {"kind": "model", "user": step.skill, "system": "fixed"}

        with patch.object(runner, "preview", preview):
            d = self.dialog()
            self.wait(entered.is_set)
            for number in (2, 3, 4, 5, 6):
                d.step.setValue(number)
            self.assertEqual(d.text.toPlainText(), "")
            self.assertEqual(d.lines.text(), "6")
            release.set()
            self.wait(lambda: d.data is not None)
            self.assertEqual(d.text.toPlainText(), "review")
            self.assertEqual(calls, ["terms", "review"])

    def test_close_during_background_scheduling_drops_all_followup_work(self):
        entered, release = Event(), Event()
        schedule = runner.schedule

        def slow(snapshot, request):
            entered.set()
            release.wait(3)
            return schedule(snapshot, request)

        with patch.object(runner, "schedule", slow), patch.object(runner, "preview") as preview:
            d = self.dialog()
            self.wait(entered.is_set)
            job = d.pending
            d.reject()
            self.assertTrue(job.stop.is_set())
            release.set()
            self.assertTrue(QThreadPool.globalInstance().waitForDone(3000))
            self.app.processEvents()
            self.assertIsNone(d.plan)
            preview.assert_not_called()

    def test_invalid_selection_and_preview_failure_do_not_expand_or_expose_details(self):
        with patch.object(runner, "preview") as preview:
            invalid = self.dialog(request=replace(self.request, ids=()))
            self.wait(lambda: invalid.pending is None)
            self.assertEqual(invalid.scope.objectName(), "danger")
            self.assertFalse(invalid.step.isEnabled())
            self.assertFalse(invalid.tabs.isEnabled())
            preview.assert_not_called()
        with patch.object(runner, "preview", side_effect=ValueError("SENSITIVE")):
            d = self.dialog()
            self.wait(lambda: d.kind.text() == "预览失败")
            self.assertNotIn("SENSITIVE", d.text.placeholderText())
            self.assertFalse(d.copy.isEnabled())
        d.next.click()
        self.wait(lambda: d.data is not None)
        self.assertTrue(d.text.toPlainText())

    def test_small_screen_keeps_navigation_content_and_close_visible(self):
        screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 640, 480))
        with patch.object(PreviewDialog, "screen", return_value=screen):
            d = self.dialog()
        self.wait(lambda: d.data is not None)
        self.assertLessEqual(d.height(), 420)
        self.assertLessEqual(d.width(), 612)
        self.assertGreaterEqual(d.text.height(), 80)
        for widget in (d.step, d.next, d.tabs, d.text, d.close_button):
            self.assertTrue(widget.isVisible())
            self.assertTrue(d.rect().contains(widget.mapTo(d, widget.rect().bottomRight())))
