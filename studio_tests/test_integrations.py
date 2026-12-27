import json
import os
from dataclasses import replace
from unittest.mock import Mock, patch

import httpx
from support import Isolated

from studio.bridge import TranslatorBridge
from studio.bridge_page import BridgePage
from studio.connection import Connection
from studio.documents import BASE, Document
from studio.fragments import fragment_plan


class BridgeTests(Isolated):
    def test_project_snapshot_is_opt_in_for_both_engines(self):
        page = Mock()
        page.app.run.side_effect = lambda title, start, *args, **kwargs: start(None)
        ws = Mock(active_terms={"ミカ": "美嘉"}, notes={"ミカ": "团长"})
        ws.document.options = dict(BASE, story_notes=ws.notes)
        ws.policy = {"HistoryMode": "Story", "HistoryChars": 192, "HistorySize": 4}
        for project, enabled, unity in (
            (None, True, False),
            (ws, False, False),
            (ws, True, False),
            (ws, True, True),
        ):
            page.app.ws = project
            page.use_project.isChecked.return_value = enabled
            ws.unity = unity
            BridgePage.start(page)
            sent = page.bridge.start.call_args.kwargs
            notes = sent["options"].get("story_notes", {})
            self.assertEqual(notes, ws.notes if project and enabled else {})
            self.assertIsNot(notes, ws.notes)
            self.assertEqual(sent["terms"], ws.active_terms if project and enabled else {})

    def test_bridge_selects_only_visible_sg_fields_and_restarts_cleanly(self):
        bridge = TranslatorBridge()
        self.addCleanup(bridge.stop)
        conn = Connection(model="local-test", retries=0)
        notes = {"ミカ": "店主的徒弟", "商人": "不可发送"}
        terms = {"ミカ": ["美嘉", "团长", "lock"]}
        rows = ["<SG商人:ミカだ。>"]
        body = {"messages": [{"role": "user", "content": json.dumps(rows)}]}
        with (
            patch("llm.HTTPBackend.complete", return_value="控制符【1】来了。") as model,
            httpx.Client(timeout=5, trust_env=False) as local,
        ):
            for settings in (dict(BASE, story_notes=notes), BASE.copy()):
                url = bridge.start(conn, 0, terms=terms, options=settings)
                notes.clear()
                result = local.post(url, json=body)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(
                    json.loads(result.json()["choices"][0]["message"]["content"]),
                    ["<SG商人:美嘉来了。>"],
                )
                bridge.stop()
        first, last = (call.args[0]["messages"][-1]["content"] for call in model.call_args_list)
        self.assertIn("ミカ：店主的徒弟", first)
        self.assertIn("#专名 美嘉 团长", first)
        self.assertNotIn("不可发送", first)
        self.assertNotIn("剧情参考", last)

    def test_optional_api_preserves_sg_and_does_not_inherit_environment(self):
        bridge = TranslatorBridge()
        self.addCleanup(bridge.stop)
        conn = Connection(model="local-test", endpoint="http://127.0.0.1:8080/v1")
        self.assertFalse(bridge.running)
        with patch.dict(os.environ, {"LLM_RETRIES": "-10", "LLM_TEMPERATURE": "bad"}):
            url = bridge.start(conn, 0, terms={"ミカ": ["美嘉", "", "lock"]}, options=BASE.copy())
            self.assertNotIn("http://127.0.0.1:8080", url)
            self.assertTrue(bridge.running)
            with httpx.Client(timeout=5, trust_env=False) as local:
                health = local.get(url.split("/v1/")[0] + "/health")
                self.assertEqual(health.json()["prompt"], "sakura2")
                self.assertEqual(local.get(url.split("/v1/")[0] + "/docs").status_code, 404)
                data = {"messages": [{"role": "user", "content": json.dumps(["ミカ", "<SG:ミカ>"])}]}
                result = local.post(url, json=data)
                self.assertEqual(
                    json.loads(result.json()["choices"][0]["message"]["content"]), ["美嘉", "<SG:美嘉>"]
                )
            self.assertEqual(os.environ["LLM_TEMPERATURE"], "bad")
        bridge.stop()
        self.assertFalse(bridge.running)

    def test_loopback_service_cannot_use_itself_as_provider(self):
        bridge = TranslatorBridge()
        self.addCleanup(bridge.stop)
        with self.assertRaises(ValueError):
            bridge.start(
                replace(Connection(model="x"), endpoint="http://127.0.0.1:1500/v1"),
                1500,
                terms={},
                options=BASE,
            )


class FragmentTests(Isolated):
    def test_wait_conflicts_and_locked_terms(self):
        doc = Document({"data": {"星の鍵": "", "星の鍵\r\n商人": "", "商人": "店主"}})
        self.assertEqual(fragment_plan(doc), ({}, {"星の鍵"}))
        doc.set("星の鍵\r\n商人", "星之钥\r\n商人")
        self.assertEqual(fragment_plan(doc), ({"星の鍵": "星之钥"}, set()))
        doc.apply_options({**doc.options, "terms": {"星の鍵": ["星钥", "", "lock"]}})
        self.assertEqual(fragment_plan(doc), ({}, set()))
        ambiguous = Document({"data": {"星の鍵": "", "星の鍵\n道": "星之钥\n路", "道\n星の鍵": "路\n星钥"}})
        self.assertEqual(fragment_plan(ambiguous), ({}, set()))

    def test_cross_line_expressions_and_bad_digits(self):
        for src, dst in (
            ("甲\n20個以上", "甲\n大于20个"),
            (chr(96) + "鍵\n町\n雨" + chr(96), chr(96) + "钥匙\n镇\n雨" + chr(96)),
        ):
            single = src.splitlines()[1]
            doc = Document({"data": {single: "", src: dst}})
            self.assertEqual(fragment_plan(doc), ({}, set()))
