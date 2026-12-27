"""Offline template selection and isolated local storage. No game or model is opened."""

import json
import sys
from unittest.mock import patch

from PySide6.QtCore import QEvent, QLockFile, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from support import Isolated

from studio.harness.planner import plan
from studio.recipe_dialog import (
    _BUILTINS,
    RecipeDialog,
    _change,
    _checked,
    _Editor,
    _path,
    _read,
)
from studio.widgets import style


class RecipeTests(Isolated):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        style(cls.app)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        super().setUp()
        self.errors = []
        self.enterContext(patch.object(sys, "excepthook", lambda k, v, tb: self.errors.append(v)))
        self.path = self.home / "SakuraRPGTools/assistant-recipes.json"
        self.assertEqual(_path(), self.path)
        self.addCleanup(self.finish)

    def finish(self):
        self.app.processEvents()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.errors, [])

    def dialog(self, current=""):
        dialog = RecipeDialog(None, current)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.show()
        self.app.processEvents()
        return dialog

    def modal(self, button, expected, action):
        def interact():
            window = self.app.activeModalWidget()
            try:
                self.assertIsInstance(window, expected)
                action(window)
            finally:
                if window and window.isVisible():
                    window.reject()

        QTimer.singleShot(0, interact)
        button.click()
        if self.errors:
            raise self.errors.pop()

    def test_builtins_map_to_intended_local_skills_and_scope(self):
        expected = {
            "提取专有术语": (("terms",), "all"),
            "角色关系与称谓": (("story",), "all"),
            "校对对白文体": (("review",), "translated"),
            "剧情与世界设定": (("story",), "all"),
            "数字与条件边界": (("review",), "translated"),
            "漏译与主客体": (("review",), "translated"),
            "复核质量提示": (("review",), "issues"),
            "综合分析": (("terms", "story", "review"), "all"),
        }
        for engine in ("rpg", "unity"):
            facts = {"engine": engine, "total": 26, "translated": 21, "issues": 4, "terms": 1, "memories": 2}
            for name, goal in _BUILTINS.items():
                with self.subTest(name=name, engine=engine):
                    value = plan(_checked(goal), facts)
                    self.assertEqual((value.skills, value.focus), expected[name])
        self.assertEqual(expected.keys(), _BUILTINS.keys())
        self.assertFalse(self.path.exists())

    def test_only_use_accepts_and_returns_text_without_writing(self):
        goal = _BUILTINS["数字与条件边界"]
        dialog = RecipeDialog(None, goal)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.instruction, "")
        self.assertEqual(dialog.preview.toPlainText(), goal)
        QTimer.singleShot(0, dialog.use.click)
        self.assertEqual(dialog.exec(), QDialog.Accepted)
        self.assertEqual(dialog.instruction, goal)
        self.assertFalse(self.path.exists())

    def test_search_keyboard_empty_state_and_builtin_protection(self):
        dialog = self.dialog()
        self.assertTrue(dialog.preview.isReadOnly())
        self.assertFalse(dialog.modify.isVisible())
        self.assertFalse(dialog.remove.isVisible())
        dialog._delete()
        dialog._edit()
        dialog.search.setText("没有匹配的内容")
        self.assertTrue(dialog.empty.isVisible())
        self.assertFalse(dialog.use.isEnabled())
        self.assertFalse(dialog.copy.isEnabled())
        dialog.accept()
        self.assertTrue(dialog.isVisible())
        dialog.search.setText("くれる")
        self.assertEqual(dialog.model.items, ["漏译与主客体"])
        QTest.keyClick(dialog.table, Qt.Key_Return)
        self.assertEqual(dialog.instruction, _BUILTINS["漏译与主客体"])
        self.assertFalse(self.path.exists())

    def test_save_current_edit_rename_and_confirm_delete_across_windows(self):
        current = "只提取专有道具名。\n保留日文中的中点。"
        dialog = self.dialog(current)

        def create(editor):
            self.assertEqual(editor.body.toPlainText(), current)
            editor.name.setText("道具")
            editor.save.click()

        self.modal(dialog.create, _Editor, create)
        self.assertEqual(dialog.instruction, "")
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.title.text(), "道具")
        self.assertTrue(dialog.modify.isVisible())
        self.assertEqual(json.loads(self.path.read_bytes()), {"version": 1, "templates": {"道具": current}})
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        dialog.cancel.click()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertEqual(dialog.instruction, "")

        second = self.dialog()
        next_goal = "只提取组织名和技能名。"

        def rename(editor):
            self.assertEqual(editor.name.text(), "道具")
            editor.name.setText("组织与技能")
            editor.body.setPlainText(next_goal)
            editor.save.click()

        self.modal(second.modify, _Editor, rename)
        self.assertEqual(_read(), {"组织与技能": next_goal})
        self.assertEqual(second.preview.toPlainText(), next_goal)
        self.modal(second.remove, QMessageBox, lambda msg: msg.defaultButton().click())
        self.assertEqual(_read(), {"组织与技能": next_goal})
        third = self.dialog()
        third.use.click()
        self.assertEqual(third.instruction, next_goal)

        def confirm(msg):
            next(btn for btn in msg.buttons() if msg.buttonRole(btn) == QMessageBox.DestructiveRole).click()

        self.modal(second.remove, QMessageBox, confirm)
        self.assertEqual(_read(), {})
        self.assertFalse(second.remove.isVisible())
        self.assertEqual(third.instruction, next_goal)

    def test_copy_and_validation_never_overwrite_other_templates(self):
        dialog = self.dialog()
        original = dialog.preview.toPlainText()

        def save_copy(editor):
            self.assertEqual(editor.body.toPlainText(), original)
            editor.name.setText(dialog.title.text())
            editor.save.click()
            self.assertTrue(editor.isVisible())
            self.assertIn("名称", editor.notice.text())
            editor.name.setText("专名整理")
            editor.body.setPlainText("术" * 1201)
            editor.save.click()
            self.assertIn("1200", editor.notice.text())
            self.assertFalse(self.path.exists())
            editor.body.setPlainText("只提取地名。")
            editor.save.click()

        self.modal(dialog.copy, _Editor, save_copy)
        self.assertEqual(_read(), {"专名整理": "只提取地名。"})
        self.assertEqual(_BUILTINS["提取专有术语"], original)
        self.modal(dialog.modify, _Editor, lambda editor: editor.cancel.click())
        self.assertEqual(_read(), {"专名整理": "只提取地名。"})

    def test_reject_private_fields_hidden_characters_and_excess_text(self):
        for private in (
            "sk-test123",
            "api_key=EXAMPLE",
            "key=EXAMPLE",
            "密钥：EXAMPLE",
            "Bearer EXAMPLE",
            "http://127.0.0.1/v1",
            "ｈｔｔｐｓ：／／example.invalid",
            "example.invalid",
            "127.0.0.1:8080",
            "[::1]",
            "localhost:8080",
            r"C:\games\sample",
            "../sample",
            '{"source":"test"}',
            "model=example",
            "核对\u200b术语",
            "test\x00text",
            " ",
            "",
        ):
            with self.subTest(private=private):
                for fields in ((private, "合法指令"), ("合法名称", private)):
                    with self.assertRaises(ValueError):
                        _change(None, fields)
        for fields in (("名" * 49, "合法指令"), ("合法名称", "术" * 1201)):
            with self.assertRaises(ValueError):
                _change(None, fields)
        dialog = self.dialog("只提取地名。密钥：EXAMPLE")
        self.assertEqual(dialog.current, "")
        dialog.create.click()
        self.assertEqual(dialog.notice.objectName(), "danger")
        self.assertNotIn("EXAMPLE", dialog.notice.text())
        self.assertFalse(self.path.exists())
        self.assertEqual(_checked("术" * 1200), "术" * 1200)
        normal = "日译中工程：核对任务时限 12:30:45 和完成条件。"
        self.assertEqual(_checked(normal), normal)

    def test_parallel_changes_merge_without_lost_updates(self):
        _change(None, ("Ａ", "只核对数字"))
        stale = self.dialog()
        newer = self.dialog()
        _change(None, ("B", "只核对语气"))
        with self.assertRaises(ValueError):
            _change(None, ("a", "只核对数字"))
        newer.refresh.click()
        self.assertIn("B", newer.model.items)
        _change(("Ａ", "只核对数字"), ("Ａ", "只核对漏译"))

        def change_old(editor):
            editor.body.setPlainText("只提取地名")
            editor.save.click()
            self.assertIn("其他窗口", editor.notice.text())
            self.assertTrue(editor.isVisible())

        self.modal(stale.modify, _Editor, change_old)
        with self.assertRaises(ValueError):
            _change(("Ａ", "只核对数字"), None)
        self.assertEqual(_read(), {"Ａ": "只核对漏译", "B": "只核对语气"})

    def test_unreadable_templates_stay_intact_and_builtins_work(self):
        self.path.parent.mkdir(parents=True)
        for raw in (
            b"{",
            b'{"version":true,"templates":{}}',
            b'{"version":1,"templates":{"A":"abc","A":"def"}}',
            b'{"version":1,"templates":{"A":"api_key=EXAMPLE"}}',
            b'{"version":1,"templates":{"A":1}}',
            b'{"version":1,"templates":{},"connection":{}}',
        ):
            self.path.write_bytes(raw)
            with self.assertRaises(ValueError):
                _change(None, ("正常", "只提取人名"))
            self.assertEqual(self.path.read_bytes(), raw)
        dialog = self.dialog()
        self.assertFalse(dialog.create.isEnabled())
        self.assertFalse(dialog.copy.isEnabled())
        self.assertTrue(dialog.use.isEnabled())
        dialog.use.click()
        self.assertIn(dialog.instruction, _BUILTINS.values())

    def test_link_lock_and_failed_atomic_write_keep_prior_file(self):
        _change(None, ("测试", "只提取人名"))
        before = self.path.read_bytes()
        with patch("studio.recipe_dialog.projects._linked", return_value=True), self.assertRaises(ValueError):
            _change(None, ("新增", "只提取地名"))
        lock = QLockFile(str(self.path) + ".lock")
        self.assertTrue(lock.tryLock(0))
        try:
            with self.assertRaises(ValueError):
                _change(None, ("新增", "只提取地名"))
        finally:
            lock.unlock()
        with patch("studio.recipe_dialog.atomic_write", side_effect=OSError("EXAMPLE")):
            with self.assertRaises(ValueError) as exc:
                _change(("测试", "只提取人名"), None)
            self.assertNotIn("EXAMPLE", str(exc.exception))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
