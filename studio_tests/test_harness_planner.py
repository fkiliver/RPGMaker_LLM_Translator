"""No project, model or network is required to plan a translation task."""

from dataclasses import FrozenInstanceError
from unittest import TestCase
from unittest.mock import Mock

from studio.harness.planner import Plan, plan

FACTS = {
    "engine": "rpg",
    "total": 20,
    "translated": 8,
    "issues": 3,
    "terms": 5,
    "memories": 1,
}
ALL = ("terms", "story", "review")


class LocalPlanning(TestCase):
    def test_workbench_examples(self):
        for goal, skills, focus in (
            ("整理角色名、地名和道具，给出统一译名", ("terms",), "all"),
            ("梳理人物关系、口吻和剧情线索", ("story",), "all"),
            ("检查已译对白的姓名、语义与数字条件", ("review",), "translated"),
            ("先提取术语，再梳理关系，最后检查已译对白", ALL, "all"),
        ):
            with self.subTest(goal=goal):
                result = plan(goal, FACTS)
                self.assertIsInstance(result, Plan)
                self.assertEqual((result.skills, result.focus), (skills, focus))
                self.assertEqual(result.instruction, goal)
                self.assertEqual(result.mode, "local")
                self.assertFalse(result.warnings)
                self.assertIn("确认", result.summary)
                self.assertLessEqual(len(result.summary), 80)
                with self.assertRaises(FrozenInstanceError):
                    result.mode = "model"

    def test_skill_selection_and_order(self):
        for goal, skills in (
            ("把人物统一一下", ("terms",)),
            ("统一人名、物品名和别名", ("terms",)),
            ("梳理角色之间的关系和世界观", ("story",)),
            ("查查错别字和错译", ("review",)),
            ("帮我看看翻译有没有问题", ("review",)),
            ("把译文过一遍", ("review",)),
            ("识别人名中的别名", ("terms",)),
            ("整理人名/地名/道具", ("terms",)),
            ("润色译文，保留原来的换行和人名", ("review",)),
            ("先校对，再梳理剧情和术语，补充术语", ALL),
            ("统一译名，别改译文，也不要自动覆盖", ("terms",)),
            ("整理术语和剧情，不做校对", ("terms", "story")),
            ("不要提取术语和剧情，只做校对", ("review",)),
            ("只校对术语一致性，别做剧情", ("review",)),
            ("全面分析，跳过术语", ("story", "review")),
            ("提取术语不要校对", ("terms",)),
            ("只抽术语不整理剧情", ("terms",)),
            ("统一人名，剧情先不做", ("terms",)),
            ("不做术语只校对", ("review",)),
            ("全部做一遍，术语除外", ("story", "review")),
            ("先别分析剧情，其他都做", ("terms", "review")),
            ("用語集だけ作ってください", ("terms",)),
            ("登場人物の関係を整理して", ("story",)),
            ("ストーリーは不要、用語だけ抽出", ("terms",)),
            ("用語を抽出して、ストーリーは不要です", ("terms",)),
            ("人物関係を整理し、翻訳済みのセリフを確認してください", ("story", "review")),
            ("用語は抽出せず、訳文をチェックして", ("review",)),
            ("翻訳ミスを探して", ("review",)),
            ("Standardize character names", ("terms",)),
            ("Outline the character relationships and lore", ("story",)),
            ("Glossary only, no story or review.", ("terms",)),
            ("Review the dialogue without extracting terms.", ("review",)),
            ("Do everything but don't review.", ("terms", "story")),
        ):
            with self.subTest(goal=goal):
                self.assertEqual(plan(goal, FACTS).skills, skills)

    def test_scope_requires_user_evidence(self):
        for goal, skills, focus in (
            ("检查译文有没有问题", ("review",), "all"),
            ("只核对问题行", ("review",), "issues"),
            ("只看问题", ("review",), "issues"),
            ("仅从已译条目中提取人名", ("terms",), "translated"),
            ("只校对已有译文", ("review",), "translated"),
            ("問題のある行だけチェック", ("review",), "issues"),
            ("翻訳済みの台詞を見直して", ("review",), "translated"),
            ("Only review flagged lines.", ("review",), "issues"),
            ("Check for spelling issues.", ("review",), "all"),
            ("Check translated strings and flag issues.", ("review",), "translated"),
            ("Polish the existing translations.", ("review",), "translated"),
            ("Extract terms from translated lines.", ("terms",), "translated"),
        ):
            with self.subTest(goal=goal):
                result = plan(goal, dict(FACTS, engine="unity"))
                self.assertEqual((result.skills, result.focus), (skills, focus))

    def test_empty_scope_never_expands(self):
        for goal, focus in (
            ("只看问题行", "issues"),
            ("只检查已译", "translated"),
            ("校对", "all"),
        ):
            with self.subTest(goal=goal):
                result = plan(goal, dict(FACTS, translated=0, issues=0))
                self.assertEqual(result.focus, focus)
                self.assertTrue(result.warnings)
                self.assertEqual(result.skills, ("review",))

    def test_unsupported_goals_do_not_default_to_all(self):
        for goal in (
            "帮我翻译剩余的游戏文本",
            "把剧情翻译成中文",
            "用术语表翻译整个游戏",
            "按术语表翻译这段话",
            "只翻译还没翻的剧情",
            "翻译校对后直接应用",
            "全て中国語に翻訳して",
            "Translate character names.",
            "只检查未译行",
            "仅从未翻译的文本里提取术语",
            "跳过问题行，整理术语",
            "Extract terms from untranslated entries only.",
            "别做术语和校对",
            "不要校对",
            "明天天气如何",
            "Write a song",
        ):
            with (
                self.subTest(goal=goal),
                self.assertRaisesRegex(ValueError, "翻译剩余"),
            ):
                plan(goal, FACTS)


class ModelPlanning(TestCase):
    def test_one_call_uses_only_goal_and_project_counts(self):
        goal = "  先梳理关系，再统一名字，最后复核。  "
        ask = Mock(return_value={"skills": ["review", "story", "terms"], "focus": "all"})
        result = plan(
            goal,
            dict(FACTS, path="private", lines=["dialogue"], api_key="credential"),
            ask,
        )
        ask.assert_called_once()
        task, prompt, payload = ask.call_args.args
        self.assertEqual(task, "plan")
        for field in (
            "JSON",
            "terms",
            "story",
            "review",
            "focus",
            "issues",
            "translated",
            "只读",
        ):
            self.assertIn(field, prompt)
        self.assertNotIn(goal.strip(), prompt)
        self.assertEqual(payload, {"goal": goal.strip(), "facts": FACTS})
        self.assertEqual(result.mode, "model")
        self.assertEqual(result.instruction, goal.strip())
        self.assertEqual(result.skills, ALL)
        self.assertEqual(result.summary, plan(goal, FACTS).summary)

    def test_model_handles_goals_outside_local_vocabulary(self):
        ask = Mock(return_value={"skills": ["story"]})
        result = plan("弄清楚这两个人以前到底什么交情", FACTS, ask)
        self.assertEqual((result.skills, result.focus), (("story",), "all"))
        self.assertEqual(result.mode, "model")

    def test_invalid_model_data_has_no_fallback_or_echo(self):
        for reply in (
            None,
            [],
            {},
            "private",
            {"skills": []},
            {"skills": None},
            {"skills": "review"},
            {"skills": [None]},
            {"skills": [{}]},
            {"skills": [["story"]]},
            {"skills": ["terms", "terms"]},
            {"skills": ["review", "execute"]},
            {"skills": ["translate"]},
            {"skills": ["../private"]},
            {"skills": ["terms"], "focus": "unchecked"},
            {"skills": ["review"], "focus": []},
            {"skills": ["terms"], "path": "private"},
            {"skills": ["terms"], "instruction": "private"},
            {"skills": ["story"], "summary": "private"},
            {"skills": ["review"], "tool_calls": ["private"]},
        ):
            with self.subTest(reply=reply):
                ask = Mock(return_value=reply)
                with self.assertRaises(ValueError) as error:
                    plan("提取术语", FACTS, ask)
                ask.assert_called_once()
                self.assertNotIn("private", str(error.exception))

    def test_model_cannot_override_explicit_constraints(self):
        for goal, reply in (
            ("只做术语", {"skills": ["terms", "story"]}),
            ("用語だけ", {"skills": ["review"]}),
            ("Skip story, extract terms", {"skills": ["story"]}),
            ("不要校对，整理剧情", {"skills": ["story", "review"]}),
            ("核对问题行", {"skills": ["review"], "focus": "all"}),
            ("只检查已译", {"skills": ["review"], "focus": "issues"}),
            ("只看问题行", {"skills": ["terms"], "focus": "issues"}),
            ("核对译文", {"skills": ["review"], "focus": "translated"}),
        ):
            with self.subTest(goal=goal), self.assertRaisesRegex(ValueError, "不符"):
                plan(goal, FACTS, Mock(return_value=reply))

    def test_missing_model_scope_preserves_user_filter(self):
        result = plan("检查问题行", FACTS, Mock(return_value={"skills": ["review"]}))
        self.assertEqual(result.focus, "issues")

    def test_cancellation_is_not_retried(self):
        ask = Mock(side_effect=InterruptedError)
        with self.assertRaises(InterruptedError):
            plan("提取术语", FACTS, ask)
        ask.assert_called_once()

    def test_bad_inputs_are_never_sent(self):
        for goal in (
            None,
            "",
            1,
            " \n ",
            "术语" + "字" * 1199,
            "剧情\0",
            "校对\u202e",
            "术语\ud800",
            r"提取 C:\games\private 的术语",
            "检查 /tmp/private",
            r"校对 ..\private",
            "根据 game/data.json 整理术语",
            "梳理剧情 https://example.com",
            "提取人名并覆盖游戏",
            "删除术语",
            "读取文件然后校对",
            "提取术语然后执行命令",
            "Review and overwrite files.",
        ):
            ask = Mock()
            with self.subTest(goal=goal), self.assertRaises(ValueError):
                plan(goal, FACTS, ask)
            ask.assert_not_called()
        for facts in (
            None,
            {},
            dict(FACTS, engine="private"),
            dict(FACTS, issues=True),
            dict(FACTS, terms=-1),
        ):
            ask = Mock()
            with self.subTest(facts=facts), self.assertRaises(ValueError):
                plan("剧情", facts, ask)
            ask.assert_not_called()

    def test_instruction_is_never_silently_truncated(self):
        goal = "术语" + "字" * 1198
        self.assertEqual(plan(goal, FACTS).instruction, goal)
