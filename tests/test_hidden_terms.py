"""Hidden names must not affect translated prose or change on restoration."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from Mtool.context import Window
from Mtool.game_text import needs_translation, signature, visible
from Mtool.glossary import Glossary, Protection
from Mtool.main import build_config, run_data
from Mtool.story_notes import select_notes
from Mtool.translator import translate_text
from studio.quality import audit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Translator++"))
try:
    import api
    import llm
finally:
    sys.path.pop(0)

TERMS = {"ミカ": ["美嘉", "隐藏姓名", "lock"], "レン": ["莲", "队长", "lock"]}
NOTES = {"ミカ": "隐藏人物", "レン": "与店主相熟"}


def config(**extra):
    return build_config(
        {
            "model_type": "sakura2",
            "use_dict": True,
            "dict": TERMS,
            "story_notes": NOTES,
            "retries": 0,
            **extra,
        },
        use_env=False,
    )


def model(payload):
    return payload["messages"][-1]["content"].split("中文：")[-1].replace("だ。", "来了。")


class HiddenNames(unittest.TestCase):
    def test_custom_attribute_and_script_are_immutable_and_not_terms(self):
        locked = Glossary.from_dict(TERMS)
        ordinary = Glossary.from_dict({"ミカ": "美嘉", "レン": "莲"})
        for opaque in (
            '<custom npc="ミカ">',
            "<npc alias='a>b' name='ミカ'>",
            '<mod:actor\nname = "ミカ" />',
            "<custom=ミカ>",
            '<script>actor="ミカ";</script>',
            '<SCRIPT type="a>b">\r\nactor.name = "ミカ";\r\n</Script>',
            '<script src="ミカ" />',
            "<!--\nミカ\n-->",
        ):
            with self.subTest(opaque=opaque):
                source = opaque + "レンだ。"
                expected = opaque + "莲来了。"
                self.assertEqual(signature(source), [opaque])
                self.assertEqual(ordinary.prompt(source), "レン->莲")
                self.assertEqual(select_notes(source, NOTES), {"レン": "与店主相熟"})
                plan = Protection(source, locked)
                self.assertEqual(plan.restore(plan.masked.replace("だ。", "来了。")), expected)
                self.assertNotIn("美嘉", repr(plan.hints(plan.masked)))
                self.assertEqual(audit(source, expected, locked), ((), ()))
                self.assertIn(
                    "控制符、标签或换行有变化", audit(source, expected.replace("ミカ", "美嘉"), locked)[0]
                )

    @patch("Mtool.translator.requests.Session.post")
    def test_code_only_rows_skip_model_and_local_name_replacement(self, post):
        values = [
            'actor.name = "ミカ";',
            "actor.name = ミカ;",
            'const name = "ミカ";',
            "player.profile.ミカ",
            "// ミカ",
            "<!--ミカ-->",
            '<script>actor="ミカ";</script>',
            '<portrait id="ミカ" />',
        ]
        data = dict.fromkeys(values, "")
        self.assertEqual(run_data(data, config(batch_size=8)), 0)
        self.assertEqual(data, {s: s for s in values})
        post.assert_not_called()
        for broken in ('<custom npc="ミカ"', "<script>ミカ", "<!--ミカ"):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                Protection(broken, Glossary.from_dict(TERMS))

    @patch("Mtool.translator.requests.Session.post")
    def test_visible_names_in_markup_and_display_templates_still_translate(self, post):
        def reply(*args, **kwargs):
            result = Mock(status_code=200)
            result.json.return_value = {"choices": [{"message": {"content": model(kwargs["json"])}}]}
            return result

        post.side_effect = reply
        markup = '<custom npc="ミカ">レンだ。</custom>'
        expression = '${actor.name("ミカ")}'
        template = "`" + expression + r"レンだ。\V[2]`"
        value = markup + "\r\n" + template
        self.assertEqual(translate_text(value, config(context_size=4)), value.replace("レンだ。", "莲来了。"))
        self.assertEqual(post.call_count, 2)
        for call in post.call_args_list:
            messages = call.kwargs["json"]["messages"]
            self.assertIn("レン：与店主相熟", messages[-1]["content"])
            self.assertIn("#专名 莲 队长", messages[-1]["content"])
            for hidden in ("ミカ", "美嘉", "隐藏", "npc=", "actor.name"):
                self.assertNotIn(hidden, repr(messages))
        self.assertEqual(signature("<pageant>衣装と<after>魔法"), [])
        self.assertTrue(needs_translation("HP=残り"))
        self.assertIn("残り", visible("`残り${points}`"))

    def test_translator_plus_sg_fields_and_nested_markup(self):
        backend = llm.Backend("sakura2", options={"story_notes": NOTES, "LLM_RETRIES": "0"})
        backend.complete = Mock(side_effect=model)
        self.addCleanup(llm._translate_checked.cache_clear)
        glossary = Glossary.from_dict(TERMS)
        state = SimpleNamespace(backend=backend, terms=glossary)
        source = '<SG名:<mod who="ミカ">レンだ。</mod>><SG文:<script>actor="ミカ";</script>レンだ。>'
        result, _ = api.data_translate(state, source, Window(4, "story", 128, glossary))
        self.assertEqual(result, source.replace("レンだ。", "莲来了。"))
        self.assertEqual(backend.complete.call_count, 2)
        for call in backend.complete.call_args_list:
            messages = call.args[0]["messages"]
            self.assertIn("レン：与店主相熟", messages[-1]["content"])
            for hidden in ("ミカ", "美嘉", "隐藏", "<SG", "who=", "<script>"):
                self.assertNotIn(hidden, repr(messages))
