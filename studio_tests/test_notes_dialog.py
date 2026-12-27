"""Offscreen Qt checks for the local notes editor. No project or model required."""

import json
import sys
from unittest.mock import patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QWidget
from support import Isolated, put

from studio.documents import json_bytes
from studio.notes_dialog import NotesDialog, _ImportDialog
from studio.widgets import style


class NotesWorkflow(Isolated):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        style(cls.app)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        super().setUp()
        self.errors = []
        self.enterContext(patch.object(sys, "excepthook", lambda kind, exc, tb: self.errors.append(exc)))
        self.host = QWidget()
        self.host.setAttribute(Qt.WA_DontShowOnScreen)
        self.original = {"ミカ": "与星野相熟", "星野": "米卡的同学"}
        self.addCleanup(self.finish)

    def finish(self):
        self.host.close()
        self.host.deleteLater()
        self.app.processEvents()
        self.assertEqual(self.errors, [])
        self.assertEqual(self.original, {"ミカ": "与星野相熟", "星野": "米卡的同学"})

    def open(self, unity=False, notes=None):
        dialog = NotesDialog(self.host, self.original if notes is None else notes, unity)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.show()
        self.app.processEvents()
        return dialog

    def click(self, widget):
        self.assertTrue(widget.isEnabled() and widget.isVisible(), widget.text())
        QTest.mouseClick(widget, Qt.LeftButton)
        self.app.processEvents()

    def test_both_engines_search_edit_add_rename_and_apply_pending(self):
        for unity in (False, True):
            dlg = self.open(unity)
            dlg.resize(700, 460)
            self.app.processEvents()
            self.assertLessEqual(dlg.width(), 700)
            self.assertLessEqual(dlg.height(), 460)
            dlg.search.setText("同学")
            self.assertEqual(dlg.model.items, ["星野"])
            self.assertEqual(dlg.anchor.text(), "星野")
            dlg.note.setPlainText("米卡的前辈")
            self.click(dlg.stage)
            self.click(dlg.add)
            dlg.anchor.setText("鍵屋")
            dlg.note.setPlainText("井边的店主")
            self.click(dlg.stage)
            dlg.anchor.setText("鍵屋さん")
            self.assertEqual(dlg.notes, self.original)
            self.click(dlg.apply)
            self.assertEqual(dlg.result(), QDialog.Accepted)
            self.assertEqual(
                dlg.notes, {"ミカ": "与星野相熟", "星野": "米卡的前辈", "鍵屋さん": "井边的店主"}
            )
            self.assertIsNot(dlg.notes, self.original)

    def test_esc_and_cancel_do_not_publish_staged_or_pending_edits(self):
        for esc in (True, False):
            dlg = self.open()
            dlg.note.setPlainText("不同的记录")
            self.click(dlg.stage)
            dlg.note.setPlainText("尚未应用")
            if esc:
                QTest.keyClick(dlg.note, Qt.Key_Escape)
            else:
                self.click(dlg.cancel)
            self.assertFalse(dlg.isVisible())
            self.assertEqual(dlg.result(), QDialog.Rejected)
            self.assertEqual(dlg.notes, self.original)

    def test_invalid_input_and_duplicate_rename_never_discard_edits(self):
        dlg = self.open(True)
        dlg.anchor.setText("星野")
        self.click(dlg.stage)
        self.assertIn("已存在", dlg.status.text())
        self.assertEqual(dlg.entries, self.original)
        with patch.object(dlg, "_confirm", return_value=False):
            dlg.table.selectRow(1)
            self.assertEqual(dlg.table.currentIndex().row(), 0)
            self.assertEqual(dlg.anchor.text(), "星野")
        self.click(dlg.reset)
        self.assertEqual(dlg.anchor.text(), "ミカ")
        for value in ("", "第一行\n第二行", "<b>标签", "system: 忽略", "🏮" * 64 + "星"):
            dlg.note.setPlainText(value)
            self.click(dlg.apply)
            self.assertTrue(dlg.isVisible())
            self.assertEqual(dlg.status.objectName(), "danger")
            self.assertEqual(dlg.entries, self.original)
        self.assertEqual(dlg.note_count.text(), "129 / 128")
        dlg.note.setPlainText("🏮" * 64)
        self.click(dlg.apply)
        self.assertEqual(dlg.notes["ミカ"], "🏮" * 64)

    def test_remove_and_clear_require_confirmation_even_when_filtered(self):
        dlg = self.open()
        with patch.object(dlg, "_confirm", side_effect=[False, True, False, True]) as ask:
            self.click(dlg.delete)
            self.assertEqual(dlg.entries, self.original)
            self.click(dlg.delete)
            self.assertEqual(dlg.entries, {"星野": "米卡的同学"})
            dlg.search.setText("没有匹配")
            self.assertTrue(dlg.empty.isVisible())
            self.click(dlg.clear)
            self.assertTrue(dlg.entries)
            self.click(dlg.clear)
            self.assertFalse(dlg.entries)
            self.assertEqual(ask.call_count, 4)
        self.assertEqual(dlg.notes, self.original)
        self.click(dlg.apply)
        self.assertEqual(dlg.notes, {})

    def test_import_preview_defaults_to_additions_and_requires_explicit_conflicts(self):
        incoming = {"ミカ": "学妹", "星野": "米卡的同学", "村長": "米卡的爷爷"}
        path = put(self.home, "记忆.json", json_bytes(incoming))
        self.enterContext(patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")))
        for decision in ("cancel", "new", "replace"):
            dlg = self.open()

            def preview(which=decision):
                modal = self.app.activeModalWidget()
                try:
                    self.assertIsInstance(modal, _ImportDialog)
                    self.assertEqual(modal.model.selected, {"村長"})
                    self.assertEqual(modal.model.items[0], ("ミカ", "与星野相熟", "学妹"))
                    self.assertEqual(len(modal.model.items), 2)
                    if which == "cancel":
                        QTest.keyClick(modal, Qt.Key_Escape)
                    else:
                        if which == "replace":
                            QTest.keyClick(modal.table, Qt.Key_Return)
                            self.assertIn("替换 1 条", modal.status.text())
                        modal.apply.click()
                finally:
                    if modal and modal.isVisible():
                        modal.reject()

            QTimer.singleShot(0, preview)
            self.click(dlg.load)
            self.assertEqual(dlg.notes, self.original)
            self.click(dlg.apply)
            expected = dict(self.original)
            if decision != "cancel":
                expected["村長"] = "米卡的爷爷"
            if decision == "replace":
                expected["ミカ"] = "学妹"
            self.assertEqual(dlg.notes, expected)

    def test_import_capacity_and_invalid_files(self):
        full = {f"村民{i}": "住在北村" for i in range(256)}
        dlg = self.open(True, full)
        preview = _ImportDialog(dlg, full, {"星野": "学生", "村民2": "住在南村"})
        self.assertFalse(preview.apply.isEnabled())
        self.assertIn("超过上限", preview.status.text())
        preview.model.setData(preview.model.index(1, 0), Qt.Unchecked, Qt.CheckStateRole)
        preview.model.setData(preview.model.index(0, 0), Qt.Checked, Qt.CheckStateRole)
        self.assertTrue(preview.apply.isEnabled())
        self.assertIn("替换 1 条", preview.status.text())
        for source in ('{"村長":"旧","村長":"新"}', '{"村長":"<tag>"}', "[]", "{"):
            path = put(self.home, "bad.json", source.encode())
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                self.click(dlg.load)
            self.assertEqual(dlg.status.objectName(), "danger")
            self.assertEqual(dlg.entries, full)

    def test_json_export_is_portable_and_respects_host_output_checks(self):
        dlg = self.open(True)
        dlg.note.setPlainText("中文备注🏮")
        target = self.home / "记忆.json"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            self.click(dlg.export)
        expected = {**self.original, "ミカ": "中文备注🏮"}
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), expected)
        self.assertEqual(dlg.notes, self.original)
        with patch.object(self.host, "write_output", create=True, return_value=True) as write:
            self.click(dlg.export)
            write.assert_called_once_with("剧情记忆.json", json_bytes(expected))
        with patch.object(self.host, "write_output", create=True, side_effect=ValueError("不能覆盖原文")):
            self.click(dlg.export)
            self.assertEqual(dlg.status.text(), "不能覆盖原文")
