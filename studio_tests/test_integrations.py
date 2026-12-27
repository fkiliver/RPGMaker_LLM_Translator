import json
import os
from dataclasses import replace
from unittest.mock import patch

import httpx

from support import Isolated

from studio.bridge import TranslatorBridge
from studio.connection import Connection
from studio.documents import BASE, Document
from studio.fragments import fragment_plan


class BridgeTests(Isolated):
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
