"""Offline request, glossary, and rule checks. Shared fixtures run in the JS review too."""

import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from Mtool.glossary import Glossary, Protection
from Mtool.main import build_config
from Mtool.semantics import check_rules
from Mtool.translator import InvalidOutput, translate_text


def reply(text):
    value = Mock(status_code=200)
    value.json.return_value = {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}
    return value


class GameRules(TestCase):
    def test_qualified_name_and_rule_retry_preserves_control_ids(self):
        first = Protection("ミナ（Mina）と\\V[3]の合計22点以上",
                           Glossary.from_dict({"ミナ": ["米娜", "", "lock"]}))
        retry = Protection(first.masked, Glossary(), protect_all=True, keep_markers=True, protect_rules=True)
        self.assertEqual(len(retry.mapping), 3)
        self.assertIn("专名 米娜（Mina）", first.notes["控制符【1】"])
        self.assertTrue(any("游戏变量" in n for n in retry.notes.values()))
        self.assertNotIn("22点", retry.masked)
        self.assertEqual(first.restore(retry.restore(retry.masked)), "米娜（Mina）と\\V[3]の合計22点及以上")
        self.assertEqual(Protection('<link="日本語">日本語</link>', Glossary()).masked,
                         '控制符【1】控制符【2】</link>')
        forced = Protection("日本語", Glossary.from_dict({"日本語": ["日语", "", "lock"]}))
        self.assertEqual(forced.restore(forced.masked), "日语")

    def test_restore_only_a_missing_name_variable_separator(self):
        terms = Glossary.from_dict({"ミナ": ["米娜", "角色", "lock"]})
        for shield in (True, False):
            plan = Protection(r"ミナ（Mina）、\V[40]の値", terms, protect_all=shield)
            for connector, expected in [("", "，"), ("、", "、"), ("和", "和")]:
                text = plan.masked.replace("、", connector).replace("の値", "的值")
                self.assertEqual(plan.restore(text), "米娜（Mina）" + expected + r"\V[40]的值")
        plain = Protection(r"ミナ\V[40]の値", terms)
        self.assertEqual(plain.restore(plain.masked), r"米娜\V[40]の値")

    def test_numeric_constraints(self):
        cases = Path(__file__).with_name("game-rules.json")
        for source, good, bad in json.loads(cases.read_text(encoding="utf8")):
            with self.subTest(source=source):
                check_rules(source, good)
                with self.assertRaisesRegex(ValueError, "数值条件"):
                    check_rules(source, bad)
        check_rules("道が1つ", "一条路")
        check_rules("条件は" + '${f("12点以上")}', "条件是" + '${f("12点以上")}')

    @patch("Mtool.translator.requests.Session.post")
    def test_labels_and_aliases(self, post):
        config = build_config({"retries": 0}, use_env=False)
        for label in ("日本語", "简体中文\n繁體中文", "<b>日本語</b>", "  中文（繁體）  "):
            self.assertEqual(translate_text(label, config), label)
        post.assert_not_called()
        post.return_value = reply("阅读日语")
        self.assertEqual(translate_text("日本語を読む", config), "阅读日语")
        post.return_value = reply("米娜控制符【1】")
        self.assertEqual(translate_text("ミナ（Mina）", config), "米娜（Mina）")
        post.return_value = reply("米娜（Mia）")
        with self.assertRaises(InvalidOutput):
            translate_text("ミナ（Mina）", config)
        glossary = Glossary.from_dict({"Mina": ["Mia", "", "lock"]})
        plan = Protection("ミナ（Mina）", glossary)
        self.assertEqual(plan.restore(plan.masked), "ミナ（Mia）")
        expr = '${f("（Mina）")}'
        self.assertEqual(Protection(expr, glossary).masked, "控制符【1】")

    @patch("Mtool.translator.time.sleep")
    @patch("Mtool.translator.requests.Session.post")
    def test_numeric_retry_and_failure(self, post, _sleep):
        config = build_config({"retries": 1, "model_version": "2.0beta1"}, use_env=False)
        post.side_effect = [reply("超过21点"), reply("合计控制符【1】")]
        self.assertEqual(translate_text("合計22点以上", config), "合计22点及以上")
        self.assertIn("包含边界", post.call_args.kwargs["json"]["messages"][-1]["content"])
        post.side_effect = [reply("超过22点")]
        self.assertEqual(translate_text("22点以上", config), "22点及以上")
        post.side_effect = [reply("超过22点"), reply("超过控制符【1】")]
        with self.assertRaisesRegex(InvalidOutput, "数值条件"):
            translate_text("合計22点以上", config)
        with self.assertRaisesRegex(ValueError, "数值条件"):
            Protection("22点以上", Glossary()).restore("超过22点")
