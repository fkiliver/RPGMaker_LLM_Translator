"""Offscreen tests against a temporary assistant database. No connections or game files."""

from unittest.mock import patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from support import Isolated

from studio.harness.project import Snapshot
from studio.harness.runner import Request, execute
from studio.harness.store import Store, StoreError
from studio.harness.types import Line
from studio.history_dialog import HistoryDialog
from studio.widgets import style


class HistoryWindow(Isolated):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        style(cls.app)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        super().setUp()
        self.store = Store(self.home / "tasks.sqlite3")

    def record(self, scope="a", fingerprint="now", status="paused", **options):
        config = {
            "instruction": "梳理人物称谓，复核现有译名",
            "skills": ["terms", "story", "review"],
            "mode": "model",
            "model": "local/example",
            "scope_mode": "selected",
            "ids": [1, 8, 11],
            **options,
        }
        key = self.store.create(scope, fingerprint, config, 6)
        self.store.save(
            key,
            done=2,
            status=status,
            proposals=[],
            stats={"calls": 4, "count": 0, "selected": 3},
            error="模型超时" if status == "failed" else "",
        )
        return key

    def dialog(self):
        widget = HistoryDialog(None, self.store, "a", "now")
        widget.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(self.dispose, widget)
        return widget

    def dispose(self, widget):
        widget.close()
        widget.deleteLater()
        self.app.processEvents()

    def test_empty_does_not_create_database_or_accept(self):
        dlg = self.dialog()
        dlg.show()
        self.app.processEvents()
        self.assertTrue(dlg.empty.isVisible())
        self.assertFalse(dlg.table.isVisible())
        self.assertFalse(dlg.open_task.isEnabled())
        self.assertFalse(dlg.remove.isEnabled())
        dlg.accept()
        self.assertTrue(dlg.isVisible())
        self.assertIsNone(dlg.run_id)
        self.assertFalse(self.store.path.exists())
        key = self.record()
        dlg.refresh.click()
        self.assertFalse(dlg.empty.isVisible())
        self.assertEqual(dlg.model.items[0]["id"], key)
        dlg.cancel.click()
        self.assertEqual(dlg.result(), QDialog.Rejected)
        self.assertIsNone(dlg.run_id)

    def test_project_only_order_progress_and_keyboard_open(self):
        first = self.record(status="failed")
        second = self.record(mode="local", scope_mode="range", start=3, end=17)
        self.record(scope="b", instruction="其他工程")
        before = self.store.recent("a")
        with patch.object(self.store, "load", side_effect=AssertionError("history only requires metadata")):
            dlg = self.dialog()
            self.assertEqual([row["id"] for row in dlg.model.items], [second, first])
            self.assertEqual(dlg.model.index(1, 2).data(), "术语 → 剧情 → 校对")
            self.assertEqual(dlg.model.index(1, 3).data(), "2 / 6")
            self.assertEqual(dlg.model.index(1, 4).data(), "4 次")
            self.assertEqual(dlg.model.index(1, 5).data(), "失败")
            self.assertIn("本地规则", dlg.summary.text())
            self.assertIn("第 3 至 17 行", dlg.summary.text())
            self.assertIn("纳入 3 条", dlg.summary.text())
            dlg.table.selectRow(1)
            self.assertIn("选中条目（3 条）", dlg.summary.text())
            self.assertIn("建议 0 条", dlg.summary.text())
            self.assertIn("模型超时", dlg.detail.toPlainText())
            self.assertIn("local/example", dlg.detail.toPlainText())
            self.assertTrue(dlg.detail.isReadOnly())
            QTimer.singleShot(0, lambda: QTest.keyClick(dlg.table, Qt.Key_Return))
            self.assertEqual(dlg.exec(), QDialog.Accepted)
            self.assertEqual(dlg.run_id, first)
        self.assertEqual(self.store.recent("a"), before)

    def test_local_analysis_resumes_from_history_with_original_parameters(self):
        lines = (
            Line(1, "ミカ「話して」", "美嘉「说吧」", "ミカ"),
            Line(2, "ミカ「こんにちは」", "美嘉「你好」", "ミカ"),
            Line(3, "リオ「何時ですか」", "里奥「几点了」", "リオ"),
            Line(4, "リオ「こんばんは」", "里奥「晚上好」", "リオ"),
        )
        snapshot = Snapshot("a", "now", "rpg", lines, {}, {})
        request = Request(
            skills=("terms", "story", "review"),
            instruction="整理称谓，复核现有译文",
            mode="local",
            batch=2,
            max_batches=1,
            scope_mode="selected",
            ids=(1, 2, 3, 4),
        )
        record = execute(snapshot, self.store, request=request)
        self.assertEqual(record["status"], "paused")
        self.assertEqual(Request.restore(record["config"]), request)
        dlg = self.dialog()
        QTimer.singleShot(0, dlg.open_task.click)
        self.assertEqual(dlg.exec(), QDialog.Accepted)
        for done in range(2, record["total"] + 1):
            record = execute(snapshot, Store(self.store.path), resume=dlg.run_id)
            self.assertEqual(record["done"], done)
        self.assertEqual(record["status"], "ready")
        self.assertEqual(record["stats"]["calls"], 0)
        self.assertTrue(any(item["source"] == "ミカ" for item in record["proposals"]))

    def test_changed_project_can_open_read_only_and_refresh_keeps_selection(self):
        key = self.record(
            fingerprint="old", instruction="<b>仅作文本显示</b>", scope_mode="all", focus="issues"
        )
        dlg = self.dialog()
        self.assertEqual(dlg.model.index(0, 5).data(), "已失效")
        self.assertIn("已失效", dlg.notice.text())
        self.assertIn("只读", dlg.open_task.text())
        self.assertIn("问题条目", dlg.summary.text())
        self.assertIn("<b>仅作文本显示</b>", dlg.detail.toPlainText())
        self.assertNotIn("<b>", dlg.model.index(0, 1).data(Qt.ToolTipRole))
        self.record()
        dlg.refresh.click()
        self.assertEqual(dlg.table.currentIndex().row(), 1)
        dlg.table.selectRow(0)
        self.assertEqual(dlg.open_task.text(), "打开任务")
        self.assertNotIn("已失效", dlg.notice.text())
        dlg.table.selectRow(1)
        QTimer.singleShot(0, dlg.open_task.click)
        self.assertEqual(dlg.exec(), QDialog.Accepted)
        self.assertEqual(dlg.run_id, key)

    def test_delete_prompts_defaults_to_cancel_and_keeps_other_projects(self):
        key = self.record()
        other = self.record(scope="b")
        dlg = self.dialog()
        dlg.show()
        self.app.processEvents()
        defaults = []

        def decide(confirm):
            prompt = self.app.activeModalWidget()
            defaults.append(prompt.buttonRole(prompt.defaultButton()))
            if confirm:
                next(
                    b for b in prompt.buttons() if prompt.buttonRole(b) == QMessageBox.DestructiveRole
                ).click()
            else:
                QTest.keyClick(prompt, Qt.Key_Escape)

        QTimer.singleShot(0, lambda: decide(False))
        dlg.remove.click()
        self.assertIsNotNone(self.store.load("a", key))
        self.assertEqual(dlg.model.rowCount(), 1)
        QTimer.singleShot(0, lambda: decide(True))
        dlg.remove.click()
        self.assertEqual(defaults, [QMessageBox.RejectRole] * 2)
        self.assertIsNone(self.store.load("a", key))
        self.assertIsNotNone(self.store.load("b", other))
        self.assertTrue(dlg.empty.isVisible())
        self.assertFalse(dlg.open_task.isEnabled())
        self.assertIsNone(dlg.run_id)

    def test_read_error_disables_actions_and_refresh_recovers(self):
        self.record()
        with patch.object(self.store, "recent", side_effect=StoreError("sensitive-diagnostic")):
            dlg = self.dialog()
        self.assertIn("无法读取", dlg.empty.text())
        self.assertNotIn("sensitive", dlg.empty.text())
        self.assertFalse(dlg.open_task.isEnabled())
        self.assertFalse(dlg.remove.isEnabled())
        dlg.refresh.click()
        self.assertTrue(dlg.open_task.isEnabled())
        self.assertTrue(dlg.remove.isEnabled())
        dlg.table.clearSelection()
        self.assertFalse(dlg.open_task.isEnabled())
        self.assertFalse(dlg.remove.isEnabled())

    def test_delete_cannot_discard_progress_written_during_confirmation(self):
        key = self.record()
        dlg = self.dialog()
        dlg.show()

        def updated_elsewhere():
            other = Store(self.store.path)
            other.save(
                key, done=3, status="paused", proposals=[], stats={"calls": 5}, error="本轮步数已用完。"
            )
            prompt = self.app.activeModalWidget()
            next(b for b in prompt.buttons() if prompt.buttonRole(b) == QMessageBox.DestructiveRole).click()

        QTimer.singleShot(0, updated_elsewhere)
        dlg.remove.click()
        self.assertEqual(self.store.load("a", key)["done"], 3)
        self.assertEqual(dlg.model.index(0, 3).data(), "3 / 6")
        self.assertIn("其他窗口", dlg.notice.text())
        self.assertIn("进度说明", dlg.detail.toPlainText())
        self.assertNotIn("上次错误", dlg.detail.toPlainText())
