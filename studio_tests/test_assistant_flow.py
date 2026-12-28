"""Drive the native harness through actual controls with synthetic projects only."""

import json
import sys
import time
from dataclasses import replace
from threading import Event
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from support import Isolated, put, unity

from Mtool import projects
from studio.connection import Connection
from studio.documents import Document
from studio.harness import runner
from studio.harness.project import Snapshot
from studio.harness.provider import Provider
from studio.widgets import style
from studio.window import Studio
from studio.workspace import Workspace


def sample():
    return {
        "ミカ「お姉さん、星の駅に着いたよ。」": "米卡「姐姐，到星之站啦。」",
        "星乃「ミカ、待っていたよ。」": "星乃「米卡，我在等你。」",
        "ルナ「今日は宿に泊まりましょう。」": "露娜「今天就住旅店吧。」",
        "ミカ「星乃、明日も一緒だよね？」": "米卡「星乃，明天也一起吧？」",
        "宝箱を開けますか？": "",
    }


class AssistantFlow(Isolated):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        style(cls.app)

    def setUp(self):
        super().setUp()
        self.errors = []
        self.enterContext(patch.object(sys, "excepthook", lambda k, v, tb: self.errors.append((k, v))))
        self.w = Studio(bundle=self.bundle)
        self.addCleanup(self.finish)
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.show()
        self.w.resize(1120, 690)
        self.w.confirm = lambda *args: True
        self.app.processEvents()
        self.w.adopt(Workspace("project", document=Document({"data": sample()})))
        self.a = self.w.assistant
        self.click(self.w.nav["assistant"])
        self.task, self.results = self.a.task, self.a.results
        self.a._estimate()

    def click(self, control):
        self.assertTrue(control.isVisible(), control.text())
        self.assertTrue(control.isEnabled(), control.text())
        QTest.mouseClick(control, Qt.LeftButton)
        self.app.processEvents()

    def finish(self):
        self.w.ask_save = lambda: True
        self.w.autosave.stop()
        self.w.library.timer.stop()
        if self.w.busy:
            self.w.cancel()
            self.wait()
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()
        self.assertEqual(self.w.failures, [])
        self.assertEqual(self.errors, [])

    def wait(self, check=None):
        end = time.monotonic() + 12
        while time.monotonic() < end:
            self.app.processEvents()
            if (check or (lambda: not self.w.busy))():
                self.app.processEvents()
                return
            time.sleep(0.005)
        self.fail(f"Native job timed out: {self.w.busy}, {self.errors}")

    def test_small_window_review_apply_undo(self):
        w, a = self.w, self.a
        for width, height in ((974, 603), (1000, 640), (1330, 820)):
            w.resize(width, height)
            self.app.processEvents()
            self.assertEqual((w.width(), w.height()), (width, height))
            point = self.task.start.mapTo(a.deck, self.task.start.rect().bottomRight())
            self.assertTrue(a.deck.rect().contains(point))
        self.assertEqual(a.mode.currentData(), "local")
        self.click(self.task.presets["all"])
        self.click(self.task.plan)
        self.assertEqual(self.task.selected(), ("terms", "story", "review"))
        self.click(self.task.start)
        self.wait()
        self.assertEqual(a.record["status"], "ready")
        self.assertEqual(a.record["stats"]["calls"], 0)
        self.assertFalse(w.ws.terms)
        self.click(self.results.choose_new)
        self.assertTrue(self.results.selected())
        self.click(self.results.apply)
        self.wait()
        self.assertIn("ミカ", w.ws.terms)
        self.assertIn("ルナ", w.terms.entries)
        self.assertTrue(w.ws.document.unsaved)
        self.assertEqual(a.record["status"], "applied")
        self.click(self.results.undo)
        self.wait()
        self.assertFalse(w.ws.terms)
        self.assertFalse(w.ws.document.unsaved)
        self.assertFalse(w.ws.session_dirty)
        self.assertEqual(w.ws.document.data, sample())

    def test_budget_works_without_resending_completed_steps(self):
        a = self.a
        self.task.batch.setValue(2)
        self.task.budget.setValue(1)
        self.click(self.task.start)
        self.wait()
        self.assertEqual(a.record["done"], 1)
        self.assertEqual(a.record["status"], "paused")
        for i in (2, 3):
            self.click(self.results.resume)
            self.wait()
            self.assertEqual(a.record["done"], i)
        self.assertEqual(a.record["status"], "ready")
        self.assertEqual(len(a.store.recent(a.snapshot.scope)), 1)
        self.assertFalse(a.app.ws.terms)

    def test_local_qa_jump_range_change_and_switch_clear_history(self):
        self.click(self.a.tabs.buttons["ask"])
        chat = self.a.chat
        chat.question.setText("ミカ")
        self.click(chat.send)
        self.wait()
        self.assertTrue(chat.history())
        self.click(chat.locate)
        self.assertEqual(self.w.active, "editor")
        self.assertIn("ミカ", self.w.editor.current)
        self.w.editor.search.setText("ルナ")
        self.a.open_task("terms", "visible")
        self.assertEqual([r.id for r in self.a._request().rows(self.a.snapshot)], [3])
        self.assertFalse(chat.history())
        self.w.adopt(Workspace("other", document=Document({"data": {"翻訳": ""}})))
        self.assertIsNone(self.a.record)
        self.assertIsNone(self.a.snapshot)

    def test_project_without_cache_and_first_refresh(self):
        root = unity(self.home / "unit")
        path = next(root.rglob("_AutoGeneratedTranslations.txt"))
        raw = path.read_bytes()
        path.unlink()
        card = projects.register(root, "unity", "Mono")
        ws = Workspace.open(card, bundle=self.bundle)
        self.w.adopt(ws)
        self.w.go("assistant")
        self.assertEqual(self.a.deck.currentIndex(), 3)
        self.assertTrue(self.a.memories.isEnabled())
        self.assertFalse(self.a.history.isEnabled())
        path.write_bytes(raw)
        self.w.reload_cache()
        self.wait()
        self.w.go("assistant")
        self.assertEqual(len(self.a.snapshot.lines), 2)
        self.assertEqual(self.a.deck.currentIndex(), 0)

    def test_replacing_alternative_pick_and_confirm_before_discard(self):
        rows = {"ミカ「おはよう」": "美嘉「早」", "ミカ「こんばんは」": "米卡「晚上好」"}
        self.w.adopt(Workspace("雨街", document=Document({"data": rows})))
        self.w.go("assistant")
        self.click(self.task.start)
        self.wait()
        self.assertEqual(len(self.results.items), 2)
        for i in (0, 1):
            self.results.table.selectRow(i)
            self.click(self.results.pick)
            self.assertEqual(set(self.results.selected()), {i})
        self.w.confirm = lambda *args: False
        self.assertFalse(self.w.ask_save())
        self.click(self.results.apply)
        self.assertFalse(self.w.ws.terms)

    def test_stale_task_becomes_read_only(self):
        self.click(self.task.start)
        self.wait()
        self.click(self.results.choose_new)
        self.w.go("editor")
        self.w.ws.document.set(next(iter(sample())), "米卡「内容已变更。」")
        self.w.go("assistant")
        self.assertTrue(self.results.readonly)
        self.assertTrue(self.results.target.isReadOnly())
        self.assertFalse(self.results.apply.isVisible())
        self.assertFalse(self.w.ws.terms)

    def test_cancel_keeps_first_checkpoint_and_recovers(self):
        a = self.a
        self.w.models.set_connection(Connection(model="analysis"))
        a.mode.setCurrentIndex(a.mode.findData("model"))
        self.task.batch.setValue(2)
        got = Event()
        requests = []

        def ask(provider, task, prompt, payload):
            requests.append([row["id"] for row in payload["lines"]])
            if len(requests) == 2:
                got.set()
                until = time.monotonic() + 5
                while time.monotonic() < until and not provider._cancelled():
                    time.sleep(0.01)
                raise InterruptedError()
            return {"terms": []}

        with patch.object(Provider, "__call__", ask):
            self.click(self.task.start)
            self.wait(got.is_set)
            self.assertTrue(self.w.stop.isVisible())
            self.click(self.w.stop)
            self.wait()
            self.assertEqual(a.record["status"], "paused")
            self.assertEqual(a.record["done"], 1)
            self.click(a.results.resume)
            self.wait()
        self.assertEqual(requests, [[1, 2], [3, 4], [3, 4], [5]])
        self.assertEqual(a.record["status"], "ready")
        self.assertEqual(self.w.ws.document.data, sample())

    def test_model_planning_and_generation_use_separate_connections(self):
        self.w.models.set_connection(Connection(model="sakura-test", key="base-key"))
        a = self.a
        conn = Connection(model="analysis-test", key="test-analysis-only")
        a.analyst._settings = replace(a.analyst._settings, custom=conn, reasoning="none")
        a.auto_mode()
        self.task.preset("terms")
        calls = []

        def ask(provider, task, _prompt, payload):
            calls.append((provider._connection, task, payload))
            if task == "plan":
                return {"skills": ["terms"], "focus": "all"}
            return {
                "terms": [
                    {
                        "source": "星の駅",
                        "target": "星之站",
                        "category": "地名",
                        "reason": "原文中的目的地",
                        "confidence": 0.95,
                        "evidence": [1],
                        "lock": False,
                    }
                ]
            }

        with patch.object(Provider, "__call__", ask):
            self.click(self.task.plan)
            self.wait()
            self.assertEqual(set(calls[0][2]), {"facts", "goal"})
            self.assertFalse(a.store.recent(a.snapshot.scope))
            self.click(self.task.start)
            self.wait()
        self.assertEqual([(c, t) for c, t, _ in calls], [(conn, "plan"), (conn, "terms")])
        self.assertEqual(self.w.connection().model, "sakura-test")
        self.assertEqual(self.results.items[0].target, "星之站")
        self.assertNotIn(conn.key, json.dumps(a.record))

    def test_retains_manual_drafts_when_a_project_change_makes_them_read_only(self):
        self.click(self.task.start)
        self.wait()
        item = self.results.cursor
        self.results.target.setPlainText("人工草稿")
        self.click(self.results.pick)
        checked = self.results.model.selected.copy()
        self.w.go("editor")
        self.w.ws.document.set(next(iter(sample())), "米卡「内容已变更。」")
        self.w.go("assistant")
        self.assertTrue(self.results.readonly)
        self.assertEqual(self.results.items[item].target, "人工草稿")
        self.assertEqual(self.results.model.selected, checked)
        self.assertIn("可复制草稿", self.results.message.text())
        self.assertTrue(self.a.dirty())
        self.w.confirm = lambda *args: False
        self.assertFalse(self.a.can_leave())

    def test_automatic_audit_is_opt_in_has_a_cached_report_and_never_selects_doubt(self):
        self.w.models.set_connection(Connection(model="sakura-test", key="base-key"))
        self.a.analyst._settings = replace(
            self.a.analyst._settings, custom=Connection(model="analysis-test")
        )
        self.a.auto_mode()
        self.task.preset("terms")
        self.assertEqual(self.a._request().cross_checks, 0)
        self.assertTrue(self.task.checks.isVisible())
        self.task.checks.setValue(3)
        self.task.preset("review")
        self.assertEqual(self.a._request().cross_checks, 0)
        self.task.preset("terms")
        self.assertEqual(self.a._request().cross_checks, 3)
        term = {
            "source": "星の駅",
            "target": "星之站",
            "category": "地名",
            "reason": "原文中的目的地",
            "confidence": 0.95,
            "evidence": [1],
            "lock": False,
        }
        audit = {"status": "abstain", "target": "", "reason": "需要更多证据", "evidence": [1]}
        with patch.object(Provider, "__call__", side_effect=[{"terms": [term]}, audit]) as observed:
            self.click(self.task.start)
            self.wait()
            self.assertEqual([call.args[0] for call in observed.call_args_list], ["terms", "adjudicate"])
            self.assertEqual(self.results.states, ["证据不足"])
            self.click(self.results.choose_new)
            self.assertFalse(self.results.selected())
            with patch.object(self.a, "show_verdict") as display:
                self.assertEqual(self.results.recheck.text(), "复查结果")
                self.click(self.results.recheck)
                display.assert_called_once()
                self.assertEqual(display.call_args.args[1].reason, audit["reason"])
            self.assertEqual(observed.call_count, 2)
        self.assertFalse(self.w.ws.terms)
        self.results.target.setPlainText("星站")
        self.assertEqual(self.results.recheck.text(), "复查")

    def test_guard_both_keys_before_planning_research_or_preview(self):
        self.w.models.set_connection(Connection(model="sakura-test", key="source-demo-key"))
        analysis = Connection(model="analysis-test", key="other-demo-key")
        self.a.analyst._settings = replace(self.a.analyst._settings, custom=analysis)
        self.a.auto_mode()
        with patch.object(Provider, "__call__", side_effect=AssertionError("network")):
            for key in (analysis.key, self.w.connection().key):
                question = "查找「ミカ」 " + key
                self.task.goal.setPlainText(question)
                for action in (self.a.plan, self.a.preview, lambda q=question: self.a.ask(q)):
                    with self.assertRaisesRegex(ValueError, "密钥"):
                        action()
                self.assertFalse(self.w.busy)
                self.assertFalse(self.a.store.recent(self.a.snapshot.scope))

    def test_preview_is_inert_and_masks_script_arguments(self):
        doc = Document({"data": {"ミカ「\\V[1]を見て」": "米卡「看看\\V[1]」"}})
        snap = Snapshot.capture(Workspace("临时", document=doc))
        with patch.object(Provider, "__call__", side_effect=AssertionError("network")):
            request = runner.Request(skills=("terms", "story", "review"), mode="model")
            for step in runner.schedule(snap, request).steps:
                value = runner.preview(snap, request, step)
                self.assertEqual(value["kind"], "model")
                self.assertIn(step.skill, value["system"])
                self.assertNotIn("\\V[1]", value["user"])
            for mode in ("local", "sakura"):
                request = runner.Request(mode=mode)
                value = runner.preview(snap, request, runner.schedule(snap, request).steps[0])
                self.assertIn(value["kind"], (mode, "skip"))
        self.assertFalse(self.a.store.recent(snap.scope))

    def test_import_file_from_empty_assistant_checks_only_its_own_rows(self):
        self.w.ws = None
        self.w.go("library")
        self.w.go("assistant")
        self.assertEqual(self.a.deck.currentIndex(), 4)
        self.assertFalse(hasattr(self.w, "demo_assistant"))
        self.assertFalse(hasattr(self.w, "demo"))
        with patch.object(self.w, "pick", return_value=None):
            self.click(self.a.open_text)
        self.assertIsNone(self.w.ws)
        rows = {**sample(), **{f"地図{i}": "" for i in range(11)}}
        raw = json.dumps(rows, ensure_ascii=False).encode()
        path = put(self.home, "input.json", raw)
        with patch.object(self.w, "pick", return_value=path):
            self.click(self.a.open_text)
        self.wait()
        self.assertEqual(self.w.active, "assistant")
        self.assertEqual(self.w.ws.document.data, rows)
        self.assertEqual(path.read_bytes(), raw)
        self.assertFalse(projects.catalog())
        self.a._estimate()
        self.assertEqual(len(self.a.snapshot.lines), 16)
        self.a.limit.setValue(7)
        self.a.scope.setCurrentIndex(self.a.scope.findData("sample"))
        self.wait()
        self.assertEqual(len(self.a.sample_ids), 7)
        self.click(self.task.start)
        self.wait()
        self.assertEqual(self.a.record["config"]["ids"], list(self.a.sample_ids))
        self.w.adopt(Workspace("other", document=Document({"data": {"翻訳": ""}})))
        self.assertEqual(self.results.items, [])
        self.assertIsNone(self.results.cursor)
        self.assertEqual(self.results.target.toPlainText(), "")
        self.assertEqual(self.a.sample_ids, ())

    def test_approved_notes_visible_in_context_and_round_trip(self):
        ws = self.w.ws
        ws.set_notes({"ミカ": "米卡与星乃是姐妹。", "ルナ": "露娜是向导。"})
        original = ws.document.progress()
        stored = Workspace.file(put(self.home, "draft.json", original))
        self.assertEqual(stored.notes, ws.notes)
        self.w.adopt(stored)
        self.w.show_history(next(iter(sample())))
        self.wait()
        self.assertEqual(self.w.active, "inspect")
        self.assertIn("姐妹", self.w.inspect.notes.toPlainText())
        self.assertNotIn("向导", self.w.inspect.notes.toPlainText())

    def test_unity_offline_assistant_keeps_cache_intact_and_previews_install(self):
        root = unity(self.home / "旅店")
        cache = next(root.rglob("_AutoGeneratedTranslations.txt"))
        original = "ミカ「こんにちは」=米卡「你好」\nルナ「待って」=露娜「等等」\n".encode()
        cache.write_bytes(original)
        card = projects.register(root, "unity", "Mono")
        self.w.adopt(Workspace.open(card, bundle=self.bundle))
        self.w.go("assistant")
        self.a._estimate()
        self.click(self.task.start)
        self.wait()
        self.click(self.results.choose_new)
        self.click(self.results.apply)
        self.wait()
        self.assertEqual(cache.read_bytes(), original)
        self.assertTrue(self.w.ws.terms)
        self.assertEqual(Workspace.open(card, bundle=self.bundle).terms, self.w.ws.terms)
        self.click(self.results.follow)
        self.assertEqual(self.w.active, "unity")
        self.w.go("assistant")
        self.click(self.results.undo)
        self.wait()
        self.assertFalse(Workspace.open(card, bundle=self.bundle).terms)
        self.assertEqual(cache.read_bytes(), original)
