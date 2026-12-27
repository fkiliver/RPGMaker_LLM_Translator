import unittest
from unittest.mock import Mock, patch

from Mtool.context import Window
from Mtool.glossary import Glossary
from Mtool.main import build_config, run_data
from Mtool.translator import TranslationError, make_request, translate_text

TERMS = {"ミカ": ["美嘉", "人名", "lock"], "レン": ["莲", "", "lock"], "星の鍵": "星之钥"}
CLUE = ("ミカ「星の鍵は井戸の下。」", "美嘉「星之钥在井底。」")


def config(**overrides):
    return build_config(
        dict(
            context_size=3,
            context_mode="story",
            context_chars=192,
            use_dict=True,
            dict=TERMS,
            **overrides,
        ),
        use_env=False,
    )


def merchants(count=40):
    return [(f"商人「客は{i}人だ。」", f"商人「客人有{i}位。」") for i in range(count)]


class StoryTests(unittest.TestCase):
    def test_long_recall_obeys_budget_and_prioritizes_named_speaker(self):
        w = Window.from_config(config(), [CLUE, *merchants()])
        w.add("ミカ「別の森よ。」", "米卡「另一片森林。」")
        w.add("ミカとレン「出発。」", "莲和美嘉「出发。」")
        w.add("ミカとミカ「出発。」", "美嘉「出发。」")
        expected = (CLUE, *merchants()[-2:])
        self.assertEqual(w.for_text("ﾐｶ「それを見つけた？」"), expected)
        self.assertEqual(w.for_text("旅人「星の鍵を返せ。」"), expected)
        self.assertNotIn(CLUE, w.for_text(CLUE[0]))
        self.assertFalse(w.for_text("設定"))
        copy = w.copy()
        w.add("第二章", None)
        self.assertFalse(w.for_text("ミカ「次は？」"))
        self.assertEqual(copy.for_text("ミカ「次は？」"), expected)
        for entry in merchants(96)[40:]:
            copy.add(*entry)
        self.assertEqual(len(list(copy.entries)), 96)
        self.assertNotIn(CLUE, copy.for_text("ミカ「次は？」"))
        self.assertEqual(len(copy._links), 96)

    def test_box_is_only_a_local_matching_key(self):
        w = Window.from_config(config(), [(r"\N<秘密役>うん", r"\N<秘密役>嗯"), *merchants()])
        current = r"\Name<秘密役>そう"
        history = w.for_text(current)
        self.assertEqual(history[0], ("うん", "嗯"))
        for family, version in [("sakura", "2.0beta1"), ("galtransl", "4")]:
            body = make_request("そう", config(model_type=family, model_version=version), history)
            self.assertNotIn("秘密役", str(body))
            self.assertIn("嗯", str(body))
            self.assertEqual(len(body["messages"]), 7 if family == "sakura" else 2)

    def test_bounded_memory_and_legacy_equivalence(self):
        for size in (0, 1, 2, 3, 6):
            w = Window(size, "story", 40, Glossary.from_dict(TERMS))
            for item in [CLUE, *merchants()]:
                w.add(*item)
            chosen = w.for_text("ミカ「本当？」")
            self.assertLessEqual(len(chosen), size)
            self.assertLessEqual(sum(len(s) + len(t) for s, t in chosen), 40)
            if size:
                self.assertEqual(chosen[-1], merchants()[-1])
        smart = Window(3, "smart", 192)
        for item in [CLUE, *merchants()]:
            smart.add(*item)
        self.assertEqual(smart.for_text("ミカ「本当？」"), tuple(merchants()[-3:]))

    def test_resume_skips_stale_names_and_never_crosses_event_boundary(self):
        data = dict([CLUE, *merchants(), ("ミカ「出発だ。」", "米卡「出发。」")])
        data["ﾐｶ「次は？」"] = data["ミカ「どこ？」"] = ""
        calls = []

        def translate(lines, cfg, history, *args):
            calls.append(history)
            return [line.replace("次は", "接下来").replace("どこ", "哪里") for line in lines]

        with patch("Mtool.translator._request", side_effect=translate):
            self.assertEqual(run_data(data, config(batch_size=1), boundaries=["ミカ「どこ？」"]), 0)
        self.assertEqual(calls, [(CLUE, *merchants()[-2:]), ()])
        self.assertEqual(data["ﾐｶ「次は？」"], "美嘉「接下来？」")

    @patch("Mtool.translator.time.sleep")
    @patch("Mtool.translator.requests.Session.post")
    def test_retry_preserves_literal_marker_and_locked_name(self, post, sleep):
        original = r" \C[2]ミカ\C[0]は\V[3]個と控制符【1】を見た。 "
        prompts = []

        def reply(*args, **kwargs):
            content = kwargs["json"]["messages"][-1]["content"]
            prompts.append(content)
            line = content.split("翻译成中文：")[-1]
            text = (
                line.replace(r"\V[3]", "数值")
                if len(prompts) == 1
                else line.replace("は", "看见").replace("個と", "个和").replace("を見た", "")
            )
            result = Mock(status_code=200)
            result.json.return_value = {
                "choices": [{"message": {"content": text}, "finish_reason": "stop"}]
            }
            return result

        post.side_effect = reply
        cfg = config(model_type="sakura", model_version="2.0beta1", retries=1)
        self.assertEqual(translate_text(original, cfg), r" \C[2]美嘉\C[0]看见\V[3]个和控制符【1】。 ")
        self.assertEqual(len(prompts), 2)
        self.assertIn(r"\V[3]", prompts[0])
        self.assertNotIn(r"\V[3]", prompts[1])
        self.assertIn("控制符【2】->控制符【2】 #专名 美嘉 人名", prompts[1])
        sleep.assert_called_once()

    @patch("Mtool.translator.time.sleep")
    @patch("Mtool.translator.requests.Session.post")
    def test_retry_failures_are_not_recorded(self, post, sleep):
        post.return_value = Mock(status_code=200)
        for invalid in ["控制符【2】剑控制符【1】", "控制符【1】剑", "控制符【1】剑控制符【1】"]:
            post.return_value.json.side_effect = [
                {"choices": [{"message": {"content": text}}]} for text in ("剑", invalid)
            ]
            with self.assertRaises(TranslationError):
                translate_text(r"\C[1]剣\C[0]", config(retries=1))
        self.assertEqual(post.call_count, 6)
