"""Qt workflow tests. No real games, servers, clipboard or user profiles."""

import json
import sys
import time
from threading import Event
from unittest.mock import patch

from support import Isolated, put, unity

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontInfo
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from Mtool import projects
from studio import APP_NAME, VERSION
from studio.connection import Connection
from studio.documents import json_bytes
from studio.widgets import style
from studio.window import Studio
from studio.workspace import Workspace


class NativeWorkflow(Isolated):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        style(cls.app)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        super().setUp()
        self.errors = []
        self.enterContext(patch.object(sys, "excepthook", lambda k, v, tb: self.errors.append((k, v))))
        w = self.w = Studio(bundle=self.bundle)
        self.addCleanup(self.finish)
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.resize(1248, 750)
        w.show()
        self.app.processEvents()
        w.models.set_connection(Connection(model="local-test"))
        self.enterContext(patch.object(w, "confirm", return_value=True))

    def test_product_name_is_consistent_and_fits_the_sidebar(self):
        self.assertEqual(APP_NAME, "Sakura Studio")
        self.assertEqual(self.app.applicationName(), APP_NAME)
        self.assertEqual(self.app.applicationDisplayName(), APP_NAME)
        self.assertEqual(self.w.windowTitle(), APP_NAME)
        self.w.resize(self.w.minimumSize())
        self.app.processEvents()
        labels = self.w.sidebar.findChildren(QLabel)
        self.assertEqual([v.text() for v in labels if v.text().casefold() == APP_NAME.casefold()], [APP_NAME])
        brand = self.w.sidebar.findChild(QLabel, "brand")
        self.assertEqual(brand.text(), APP_NAME)
        # Qt's offscreen backend can return synthetic square glyphs without a font database.
        if QFontInfo(brand.font()).family() == "Segoe UI":
            self.assertGreaterEqual(brand.contentsRect().width(), brand.fontMetrics().horizontalAdvance(APP_NAME))
        with patch("studio.window.QMessageBox.information") as help_dialog:
            self.w.help_box()
        self.assertEqual(help_dialog.call_args.args[1], f"{APP_NAME}  {VERSION}")

    def finish(self):
        w = self.w
        w.ask_save = lambda: True
        w.autosave.stop()
        w.library.timer.stop()
        if w.busy:
            w.cancel()
            self.wait()
        w.close()
        w.deleteLater()
        self.app.processEvents()
        self.assertEqual(self.errors, [])
        self.assertEqual(w.failures, [])

    def wait(self, until=None):
        limit = time.monotonic() + 35
        check = until or (lambda: not self.w.busy)
        while time.monotonic() < limit:
            self.app.processEvents()
            if check():
                return
            time.sleep(0.005)
        self.fail(f"Timed out during {self.w.busy!r} {self.errors}")

    def click(self, button):
        self.assertTrue(button.isEnabled() and button.isVisible(), button.text())
        QTest.mouseClick(button, Qt.LeftButton)
        self.app.processEvents()

    def open_example(self):
        self.w.scan(self.example)
        self.wait()
        self.assertEqual(self.w.active, "editor")

    def test_end_to_end_and_keyboard_navigation(self):
        w = self.w
        self.open_example()
        editor = w.editor
        editor.table.selectRow(2)
        editor.target.setPlainText("星之钥在井底。")
        self.click(w.nav["terms"])
        w.terms.src.setText("星の鍵")
        w.terms.dst.setText("星之钥")
        self.click(w.terms.save)
        self.wait()
        self.click(w.nav["editor"])
        self.assertEqual(editor.current, "星の鍵は井戸の下よ。")
        self.assertEqual(editor.target.toPlainText(), "星之钥在井底。")
        self.click(editor.accept)
        self.assertEqual(editor.table.currentIndex().row(), 3)
        self.click(w.nav["policy"])
        w.strategy.history_count.setValue(7)
        self.click(w.nav["editor"])
        self.wait()
        self.assertEqual(w.ws.document.options["context_size"], 7)
        self.click(w.nav["library"])
        self.assertEqual(w.library.model.items[0]["done"], 1)
        self.click(w.library.open)
        self.wait()
        self.assertEqual(w.ws.document.data["星の鍵は井戸の下よ。"], "星之钥在井底。")
        self.assertEqual(w.ws.terms["星の鍵"], ["星之钥", "", "lock"])
        self.assertEqual(w.editor.table.currentIndex().row(), 3)
        self.assertEqual(w.ws.document.options["context_size"], 7)

    def test_cache_preview_apply_undo_and_restore_draft(self):
        w = self.w
        root = unity(self.home / "旅店")
        w.scan(root)
        self.wait()
        self.assertEqual(w.active, "unity")
        self.click(w.nav["policy"])
        w.strategy.component.setCurrentIndex(2)
        self.click(w.strategy.defaults_button)
        self.click(w.nav["unity"])
        self.wait()
        self.click(w.unity.prepare)
        self.wait()
        self.assertIsNotNone(w.ws.plan)
        w.models.model.setEditText("different")
        self.assertIsNone(w.ws.plan)
        self.click(w.unity.prepare)
        self.wait()
        self.click(w.unity.apply)
        self.wait()
        self.assertTrue(w.ws.installed)
        self.assertIn(b"EnableTextMesh=True", w.ws.game.ini())
        self.assertIn(b"ContinueNoImage", w.ws.game.ini())
        self.click(w.unity.restore)
        self.wait()
        self.assertFalse(w.ws.installed)
        self.click(w.nav["editor"])
        w.editor.table.selectRow(1)
        self.assertIn("数字", w.editor.report.text())
        w.editor.target.setPlainText("余额至少20元")
        self.click(w.editor.accept)
        w.flush()
        self.assertEqual(w.ws.document.patch().decode(), "残金は20円以上=余额至少20元\r\n")
        w.open_card(w.ws.card)
        self.wait()
        self.assertEqual(w.ws.document.counts["done"], 1)
        self.assertEqual(w.ws.document.counts["alerts"], 0)

    def test_background_stop_resume(self):
        w = self.w
        self.open_example()
        started_second = Event()
        calls = []

        def translate(lines, config, history, idx, cancelled):
            calls.append(lines[0])
            if len(calls) == 2:
                started_second.set()
                end = time.monotonic() + 18
                while not cancelled() and time.monotonic() < end:
                    time.sleep(0.01)
            return ["译文" for _ in lines]

        with patch("Mtool.main.translate_batch", translate):
            self.click(w.editor.translate)
            self.click(w.nav["terms"])
            self.wait(started_second.is_set)
            self.assertEqual(w.active, "terms")
            self.click(w.stop)
            self.wait()
            done = w.ws.document.counts["done"]
            self.assertGreater(done, 0)
            self.assertLess(done, len(w.ws.document.required))
            before = w.ws.document.data.copy()
            w.open_card(w.ws.card)
            self.wait()
            self.assertEqual(w.ws.document.data, before)
            self.click(w.editor.translate)
            self.wait()
            self.assertEqual(w.ws.document.counts["pending"], 0)
            self.assertEqual(len(calls), len(set(calls)))

    def test_direct_game_folder_reuse_preserves_active_native_draft(self):
        w = self.w
        self.open_example()
        self.assertTrue(w.editor.local.isVisible())
        w.open_card(w.ws.card, slot="ManualTransFile.json")
        self.wait()
        self.assertFalse(w.editor.local.isVisible())
        w.ws.document.set("見つけた？", "找到了吗？")
        w.open_card(w.ws.card, slot="native")
        self.wait()
        with patch.object(w, "pick", side_effect=AssertionError("Already detected this file")):
            w.editor.manual_menu.actions()[0].trigger()
            self.wait()
        self.assertEqual(w.active, "inspect")
        self.assertEqual(w.inspect.changes["見つけた？"], "找到了吗？")
        self.assertEqual(w.inspect.changes["ミカ"], "美嘉")
        self.click(w.inspect.accept)
        self.assertEqual(w.ws.slot, "native")
        self.assertEqual(projects.catalog()[0]["slot"], "native")
        self.assertEqual(w.ws.document.counts["done"], 3)
        self.assertTrue(w.ws.folder.overlay(w.ws.document.validated()).startswith(b"PK"))

    def test_sakura_quick_profile_keeps_service_and_has_no_side_effect(self):
        w = self.w
        w.go("model")
        w.models.host.setText("http://localhost:7777/v1")
        w.models.sakura_preset()
        conn = w.connection()
        self.assertEqual(conn.endpoint, "http://localhost:7777/v1")
        self.assertEqual(conn.model, "sakura-14b-qwen3-v2.0beta1")
        self.assertEqual((conn.temperature, conn.top_p), (0.1, 0.3))
        self.assertFalse((self.home / "SakuraRPGTools/model-profile.json").exists())

    def test_switch_and_reopen_inputs(self):
        w = self.w
        self.open_example()
        w.open_card(w.ws.card, slot="ManualTransFile.json")
        self.wait()
        self.assertEqual(w.ws.document.counts["done"], 2)
        self.assertEqual(w.editor.origin.currentData(), "ManualTransFile.json")
        self.click(w.nav["library"])
        w.library.note.setPlainText("第三章")
        w.library.pin.setChecked(True)
        w.flush()
        self.assertEqual(projects.catalog()[0]["note"], "第三章")
        self.assertTrue(projects.catalog()[0]["pinned"])
        self.click(w.library.open)
        self.wait()
        self.assertEqual(w.ws.slot, "ManualTransFile.json")

    def test_replacement_preview_and_undo(self):
        w = self.w
        self.open_example()
        w.editor.target.setPlainText("月光车站")
        w.replace_text()
        w.inspect.find.setText("车站")
        w.inspect.replace.setText("驿站")
        self.click(w.inspect.check)
        self.wait()
        self.assertEqual(w.ws.document.data["月の駅"], "月光车站")
        self.click(w.inspect.accept)
        self.assertEqual(w.ws.document.data["月の駅"], "月光驿站")
        self.click(w.editor.undo)
        self.assertEqual(w.ws.document.data["月の駅"], "月光车站")

    def test_merge_default_selection_width_conflicts_and_filtered_choices(self):
        w = self.w
        self.open_example()
        w.go("terms")

        def load(name):
            with patch.object(w, "pick", return_value=self.example.parent / (name + ".json")):
                w.terms.import_terms()
                self.wait()
            self.assertEqual(w.active, "inspect")

        load("story-terms")
        self.click(w.inspect.accept)
        self.wait()
        self.assertEqual(w.active, "terms")
        load("extra-terms")
        view = w.inspect
        self.assertEqual(view.model.selected, {"ルナ", "薬草"})
        self.assertEqual(view.merge.kinds["ﾐｶ"], "冲突")
        self.assertEqual(view.merge.kinds["ｼﾛ"], "歧义")
        self.assertEqual(view.merge.kinds["シロ"], "歧义")
        self.assertEqual(view.merge.kinds["月光"], "一致")
        view.filter.setCurrentIndex(view.filter.findData("冲突"))
        view.choose(True)
        self.assertNotIn("ﾐｶ", view.model.selected)
        QTest.keyClick(view.table, Qt.Key_Space)
        self.assertIn("ﾐｶ", view.model.selected)
        view.filter.setCurrentIndex(0)
        view.search.setText("ルナ")
        self.click(view.unmark)
        self.assertEqual(view.model.selected, {"ﾐｶ", "薬草"})
        with patch.object(w, "confirm", return_value=False):
            self.click(view.accept)
        self.assertEqual(w.active, "inspect")
        self.assertEqual(w.ws.terms["ミカ"][0], "美嘉")
        self.click(view.accept)
        self.wait()
        self.assertEqual(w.active, "terms")
        self.assertEqual(w.ws.terms["ミカ"][0], "米卡")
        self.assertNotIn("ルナ", w.ws.terms)
        self.assertNotIn("ﾐｶ", w.ws.terms)
        self.assertIn("薬草", w.ws.terms)

    def test_subset_replacement_review_and_undo(self):
        w = self.w
        self.open_example()
        doc = w.ws.document
        doc.set("月の駅", "星桥")
        doc.set("ミカ", "星月")
        w.replace_text()
        w.inspect.find.setText("星")
        w.inspect.replace.setText("月")
        self.click(w.inspect.check)
        self.wait()
        w.inspect.search.setText("星桥")
        self.click(w.inspect.unmark)
        self.click(w.inspect.accept)
        self.assertEqual(doc.data["月の駅"], "星桥")
        self.assertEqual(doc.data["ミカ"], "月月")
        self.click(w.editor.undo)
        self.assertEqual(doc.data["ミカ"], "星月")

    def test_speaker_examples_and_locked_label_review(self):
        w = self.w
        data = {"ミカ「明日」": "米卡「明天」", "ミカ「今日」": "美嘉「今天」"}
        w.open_path(put(self.home, "speakers.json", json_bytes(data)))
        self.wait()
        w.go("terms")
        self.click(w.terms.find)
        self.wait()
        w.terms.table.selectRow(w.terms.model.items.index("ミカ"))
        w.terms.choose_example(w.terms.observed.findData("美嘉"))
        self.assertEqual(w.terms.dst.text(), "美嘉")
        self.click(w.terms.save)
        self.wait()
        w.go("editor")
        w.editor.filter.setCurrentIndex(w.editor.filter.findData("names"))
        self.assertEqual(w.editor.model.items, ["ミカ「明日」"])
        w.speakers()
        self.wait()
        self.assertEqual(w.inspect.changes, {"ミカ「明日」": "美嘉「明天」"})
        self.click(w.inspect.accept)
        self.assertFalse(w.editor.model.items)
        self.assertEqual(w.ws.document.data["ミカ「明日」"], "美嘉「明天」")

    def test_ini_import_keeps_endpoint_and_secret_out_of_project(self):
        w = self.w
        root = unity(self.home / "宿")
        w.scan(root)
        self.wait()
        raw = (
            '[Sakura]\r\nHistorySize=2\r\nDict={"ミカ":"美嘉"}\r\n'
            "Endpoint=http://invalid.invalid/v1\r\nApiKey=should-never-import\r\n"
        )
        preset = put(self.home, "strategy.ini", raw.encode())
        original = w.connection()
        live = root / "BepInEx/config/AutoTranslatorConfig.ini"
        previous = live.read_bytes()
        with patch.object(w, "pick", return_value=preset):
            w.unity.import_ini()
            self.wait()
        self.assertEqual(w.connection(), original)
        saved = projects.strategy(w.ws.card["id"])["options"]
        self.assertEqual(saved["HistorySize"], 2)
        self.assertEqual(saved["Dict"], {"ミカ": "美嘉"})
        self.assertNotIn("invalid.invalid", json.dumps(saved))
        self.assertNotIn("should-never-import", json.dumps(saved))
        self.assertEqual(w.strategy.history_count.value(), 2)
        self.assertEqual(live.read_bytes(), previous)

    def test_missing_marker_inserts_at_caret_preserves_multibyte_and_undo(self):
        from PySide6.QtGui import QTextCursor

        w = self.w
        source = "🔑" + r"\C[2]星の鍵\C[0]を\V[3]個"
        path = put(self.home, "marker.json", json_bytes({source: ""}))
        w.open_path(path)
        self.wait()
        e = w.editor
        before = "🔑" + r"\C[2]星之钥\C[0]，个"
        e.target.setPlainText(before)
        e.list_markers()
        self.assertEqual(e.tags, [(r"\C[2]", False), (r"\C[0]", False), (r"\V[3]", True)])
        self.assertIn("缺少", e.markers.actions()[-1].text())
        self.assertFalse(e.accept.isEnabled())
        cursor = e.target.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.movePosition(QTextCursor.Left)
        e.target.setTextCursor(cursor)
        e.markers.actions()[-1].trigger()
        self.assertEqual(e.target.toPlainText(), before[:-1] + r"\V[3]个")
        self.assertEqual(
            [item.cursor.selectedText() for item in e.target.extraSelections()],
            [r"\C[2]", r"\C[0]", r"\V[3]"],
        )
        self.assertTrue(e.accept.isEnabled())
        e.target.undo()
        self.assertEqual(e.target.toPlainText(), before)
        self.assertFalse(e.accept.isEnabled())

    def test_control_enter_in_translation_box(self):
        w = self.w
        self.open_example()
        if self.app.platformName() != "offscreen":
            self.skipTest("Only activate a window on the offscreen platform")
        w.hide()
        w.setAttribute(Qt.WA_DontShowOnScreen, False)
        w.show()
        w.activateWindow()
        w.editor.target.setPlainText("月光驿站")
        w.editor.target.setFocus()
        self.app.processEvents()
        QTest.keyClick(w.editor.target, Qt.Key_Return, Qt.ControlModifier)
        self.assertIn("月の駅", w.editor.doc.checked)
        self.assertEqual(w.editor.current, "ミカ")
        self.assertEqual(w.editor.doc.data["月の駅"], "月光驿站")

    def test_revision_conflict_export_and_recover_inside_window(self):
        w = self.w
        self.open_example()
        newer = Workspace.open(w.ws.card)
        newer.document.set("月の駅", "其他窗口的修改")
        newer.save()
        w.editor.target.setPlainText("当前窗口的修改")
        w.save_changes()
        self.assertTrue(w.last_save_error)
        self.assertTrue(w.recover.isVisible())
        progress = self.home / "copy.json"
        with patch.object(w, "destination", return_value=progress):
            w.export_doc("progress")
            self.wait()
        self.assertIn("已导出", w.status.text())
        self.assertEqual(Workspace.file(progress).document.data["月の駅"], "当前窗口的修改")
        self.assertTrue(w.last_save_error)
        with patch.object(w, "confirm", return_value=False):
            self.click(w.recover)
        self.assertEqual(w.editor.doc.data["月の駅"], "当前窗口的修改")
        self.click(w.recover)
        self.wait()
        self.assertEqual(w.editor.doc.data["月の駅"], "其他窗口的修改")
        self.assertFalse(w.last_save_error)
        self.assertFalse(w.recover.isVisible())

    def test_progress_export_and_protected_input(self):
        w = self.w
        path = put(self.home, "cache.txt", "翻訳=翻译\n".encode())
        w.open_path(path)
        self.wait()
        with self.assertRaises(ValueError):
            w.output_safe(path)
        self.click(w.editor.accept)
        progress = self.home / "resume.progress.json"
        with patch.object(w, "destination", return_value=progress):
            self.assertTrue(w.export_doc("progress"))
        self.assertEqual(Workspace.file(progress).document.checked, {"翻訳"})
        self.assertEqual(path.read_bytes(), "翻訳=翻译\n".encode())
        self.assertFalse(projects.catalog())
        self.assertFalse(w.ws.document.unsaved)

    def test_inspect_before_adopting_a_trial(self):
        w = self.w
        self.open_example()
        with patch("studio.operations.translate_one", return_value="月之站"):
            self.click(w.editor.retry)
            self.wait()
        self.assertEqual(w.active, "inspect")
        self.assertEqual(w.ws.document.data["月の駅"], "")
        self.click(w.inspect.accept)
        self.assertEqual(w.ws.document.data["月の駅"], "月之站")

    def test_ui_has_no_web_dependency_and_is_sized_for_desktop(self):
        w = self.w
        self.open_example()
        for size in ((1000, 640), (1248, 750), (1440, 900)):
            w.resize(*size)
            for key in ("library", "editor", "terms", "policy", "model", "tasks"):
                w.go(key)
                self.app.processEvents()
                self.assertEqual(w.active, key)
                self.assertEqual(w.width(), size[0])
                self.assertLessEqual(w.minimumSizeHint().width(), size[0])
                self.assertFalse(w.grab().isNull())
                self.assertIs(w.stack.currentWidget().window(), w)
        self.assertFalse({"desktop.server", "workbench", "PySide6.QtWebEngineWidgets"} & sys.modules.keys())
        self.assertFalse(w.plus.bridge.running)

    def test_ephemeral_key_clears_when_destination_changes(self):
        w = self.w
        w.go("model")
        w.models.key.setText("tmp-key")
        w.models.host.setText("http://localhost:1234/v1")
        self.assertFalse(w.connection().key)
        w.models.key.setText("tmp-key")
        w.models.save_local()
        raw = (self.home / "SakuraRPGTools/model-profile.json").read_text(encoding="utf8")
        self.assertNotIn("tmp-key", raw)
        self.assertNotIn("key", json.loads(raw))

    def test_only_layout_preferences_saved_and_bad_files_ignored(self):
        from studio import placement

        w = self.w
        w.models.key.setText("never-store-in-layout")
        w.editor.set_inspector_width(407)
        placement.save(w)
        self.assertEqual(placement.load()["inspector"], 407)
        self.assertEqual(set(placement.load()), {"width", "height", "maximized", "inspector"})
        placement.location().write_text("{}", encoding="utf8")
        self.assertEqual(placement.load(), {})
        placement.location().write_text("bad json", encoding="utf8")
        self.assertEqual(placement.load(), {})

    def test_scan_mixed_library_does_not_change_games(self):
        w = self.w
        root = self.home / "games"
        game = unity(root / "Unity project")
        path = put(root, "RPG project/ManualTransFile.json", json_bytes({"設定": ""}))
        before = sorted(p.relative_to(root) for p in root.rglob("*"))
        w.open_path(root)
        self.wait()
        self.assertEqual(w.active, "library")
        self.assertEqual(len(w.library.model.items), 2)
        self.click(w.library.filter.buttons["rpg"])
        self.assertEqual(len(w.library.model.items), 1)
        self.assertEqual(w.library.selected["family"], "rpg")
        self.assertEqual(before, sorted(p.relative_to(root) for p in root.rglob("*")))
        self.assertEqual(path.read_bytes(), json_bytes({"設定": ""}))
        w.open_path(game / "旅店.exe")
        self.wait()
        self.assertEqual(w.active, "unity")
        self.assertEqual(before, sorted(p.relative_to(root) for p in root.rglob("*")))
