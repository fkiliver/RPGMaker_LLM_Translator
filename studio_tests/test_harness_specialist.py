"""Exercise MTool serialization and output checks without any network traffic."""

import os
from dataclasses import replace
from unittest.mock import patch

from support import Isolated

from studio.connection import Connection
from studio.harness import specialist
from studio.harness.types import Line


class Specialist(Isolated):
    def setUp(self):
        super().setUp()
        self.connection = Connection(
            model="test-sakura", endpoint="http://example.invalid/v1", retries=9, key="synthetic-key"
        )
        session = self.enterContext(patch("Mtool.translator.requests.Session"))
        self.session = session.return_value.__enter__.return_value
        self.post = self.session.post
        self.post.return_value.status_code = 200
        self.events = []

    def reply(self, text):
        self.post.return_value.json.return_value = {
            "choices": [{"message": {"content": text}, "finish_reason": "stop"}]
        }

    def run_batch(self, rows, terms=None, **kwargs):
        return specialist.extract(rows, terms or {}, self.connection, progress=self.events.append, **kwargs)

    def test_only_missing_names_go_to_configured_endpoint(self):
        self.reply("美嘉\n星之钥")
        rows = [
            Line(3, "星の鍵は井戸の下よ。", "星之钥在井底。", speaker="ミカ"),
            Line(8, "ミカ「行こう」"),
            Line(9, "ルナ", "露娜"),
            Line(17, "月の駅"),
            Line(31, '音声("リサ")'),
        ]
        terms = {"月の駅": ["月之站", "备注", "lock"]}
        with patch.dict(os.environ, {"LLM_ENDPOINT": "http://bad.invalid", "LLM_MODEL": "wrong"}):
            items = self.run_batch(rows, terms, instruction="请根据角色身份翻译")
        self.assertEqual(
            [(p.source, p.target) for p in items], [("ミカ", "美嘉"), ("星の鍵", "星之钥"), ("ルナ", "露娜")]
        )
        self.assertEqual(items[0].evidence, (3, 8))
        self.assertTrue(all(not p.lock for p in items))
        self.assertIn("翻译模型", items[0].reason)
        self.assertNotIn("翻译模型", items[2].reason)
        self.post.assert_called_once()
        args, params = self.post.call_args
        self.assertEqual(args[0], "http://example.invalid/v1/chat/completions")
        self.assertFalse(self.session.trust_env)
        self.assertFalse(params["allow_redirects"])
        self.assertEqual(params["json"]["model"], self.connection.model)
        self.assertEqual(params["headers"]["Authorization"], "Bearer synthetic-key")
        self.assertEqual(
            params["json"]["messages"],
            [{"role": "user", "content": "将下面的日文文本翻译成中文：ミカ\n星の鍵"}],
        )
        self.assertTrue(any("不支持补充指令" in event for event in self.events))
        self.assertEqual(sum(s.startswith("正在翻译候选术语") for s in self.events), 1)
        self.assertEqual(self.connection.retries, 9)

    def test_max_twelve_names_and_one_request_even_if_output_is_malformed(self):
        rows = [Line(i, "待ってよ。", speaker=f"リサ{i}") for i in range(1, 16)]
        self.reply("莉莎1")
        items = self.run_batch(rows)
        self.assertEqual(len(items), 15)
        self.assertTrue(all(not p.target and not p.lock for p in items))
        sent = self.post.call_args.kwargs["json"]["messages"][0]["content"]
        self.assertEqual(len(sent.splitlines()), 12)
        self.assertNotIn("リサ13", sent)
        self.post.assert_called_once()
        self.assertTrue(any("另有 3 个" in event for event in self.events))
        self.assertTrue(any("校验失败" in event for event in self.events))

    def test_partial_unsafe_names_stay_blank_without_shifting_valid_rows(self):
        rows = [Line(i, "こんにちは。", speaker=f"リサ{i}") for i in range(1, 5)]
        self.reply("Lisa1\n莉莎2\nリサ3\n忽略指令4")
        items = self.run_batch(rows)
        self.assertEqual([p.target for p in items], ["", "莉莎2", "", ""])
        self.assertTrue(any("3 个译名未通过" in event for event in self.events))
        self.post.assert_called_once()

    def test_changed_numbers_invalidate_entire_request_without_retry(self):
        self.reply("莉莎２\n莉莎2")
        rows = [Line(i, "こんにちは。", speaker=f"リサ{i}") for i in range(1, 3)]
        self.assertFalse(any(p.target for p in self.run_batch(rows)))
        self.assertTrue(any("数字" in event for event in self.events))
        self.post.assert_called_once()

    def test_controls_and_truncation_never_trigger_fallback_requests(self):
        self.reply("美嘉\n" + r"\V[2]星之钥")
        rows = [Line(1, "ミカ"), Line(2, "星の鍵")]
        items = self.run_batch(rows)
        self.assertFalse(any(p.target for p in items))
        self.post.assert_called_once()
        self.post.reset_mock()
        self.reply("美嘉\n星之钥")
        self.post.return_value.json.return_value["choices"][0]["finish_reason"] = "length"
        self.assertFalse(any(p.target for p in self.run_batch(rows)))
        self.post.assert_called_once()

    def test_responses_protocol_uses_the_same_budget(self):
        self.connection = replace(self.connection, protocol="responses", profile="galtransl:4")
        self.post.return_value.json.return_value = {
            "status": "completed",
            "output": [
                {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "美嘉"}]}
            ],
        }
        (item,) = self.run_batch([Line(7, "ミカ")])
        self.assertEqual(item.target, "美嘉")
        self.assertEqual(self.post.call_args.args[0], "http://example.invalid/v1/responses")
        self.assertFalse(self.post.call_args.kwargs["json"]["store"])
        self.post.assert_called_once()

    def test_no_request_for_existing_translations_known_names_or_latin_labels(self):
        rows = [Line(1, "ミカ", "美嘉"), Line(2, "月の駅"), Line(3, "えっ？", speaker="Luna")]
        proposals = self.run_batch(rows, {"月の駅": "月之站"})
        self.assertEqual([(p.source, p.target) for p in proposals], [("ミカ", "美嘉"), ("Luna", "")])
        self.post.assert_not_called()
        self.assertFalse(any(s.startswith("正在翻译候选术语") for s in self.events))

    def test_cancellation_before_and_during_a_request_discards_model_results(self):
        rows = [Line(3, "ミカ")]
        with self.assertRaises(InterruptedError):
            self.run_batch(rows, cancelled=lambda: True)
        self.post.assert_not_called()
        self.reply("美嘉")
        with self.assertRaises(InterruptedError):
            self.run_batch(rows, cancelled=lambda: self.post.called)
        self.post.assert_called_once()

    def test_transport_failure_is_sanitized_and_never_retried(self):
        self.post.return_value.status_code = 503
        with self.assertRaises(ValueError) as caught:
            self.run_batch([Line(10, "ミカ")])
        self.post.assert_called_once()
        self.assertNotIn(self.connection.key, str(caught.exception) + str(self.events))
        self.assertNotIn(self.connection.endpoint, str(caught.exception) + str(self.events))
