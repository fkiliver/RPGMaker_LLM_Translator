"""Offline coverage of reviewed facts, prompt compatibility and source isolation."""

import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from Mtool.main import build_config, run_data
from Mtool.story_notes import format_notes, select_notes, validate_notes
from Mtool.translator import make_request, translate_text

HEADER = "# 剧情参考（仅供理解，勿照抄） "
LOCK = {"ミカ": ["美嘉", "团长", "lock"]}
NOTES = {"ミカ": "与莲是旧友", "レン": "性格内向", "王女": "不应出现", "美嘉": "译名不触发"}


def config(**settings):
    return build_config(
        {"model_type": "sakura2", "model_version": "2.0beta1", "retries": 0, **settings}, use_env=False
    )


def reply(text):
    response = Mock(status_code=200)
    response.json.return_value = {"choices": [{"message": {"content": text}}]}
    return response


def prompts(post):
    return [call.kwargs["json"]["messages"][-1]["content"] for call in post.call_args_list]


class StoryNoteRules(unittest.TestCase):
    def test_validation_and_independent_configs(self):
        source = {"神" * 46 + "😀": "🌙" * 64, "ﾐｶ": "A"}
        first = config(story_notes=source)
        self.assertEqual(first["story_notes"], source)
        source.clear()
        self.assertEqual(len(first["story_notes"]), 2)
        config()["story_notes"]["ミカ"] = "旧工程"
        self.assertEqual(config()["story_notes"], {})
        full = {f"人物{i}": "A" for i in range(256)}
        self.assertEqual(validate_notes(full), full)
        for invalid in (
            None,
            [],
            0,
            "",
            {1: "A"},
            {"星乃": 1},
            {"星乃": []},
            {"星": "A"},
            {"Mika": "A"},
            {"星" * 47 + "😀": "A"},
            {"星乃": "A" + "🌙" * 64},
            {"星乃": ""},
            {"星乃 ": "A"},
            {"星乃": " A"},
            {**full, "星乃": "A"},
        ):
            with self.subTest(invalid=type(invalid)), self.assertRaises(ValueError):
                config(story_notes=invalid)

    def test_no_scripts_controls_or_prompt_markers_in_either_field(self):
        for bad in [
            *"<>[]{}|=\\`#%()¥￥｜",
            "\0",
            "\n",
            "\r",
            "\t",
            "\x85",
            "\u2028",
            "\u2029",
            "\u200b",
            "\u202e",
            "\ud800",
            "system:",
            "USER ：",
            "Assistant:",
            "javascript:",
            "控制符【42】",
            "⟦S1⟧",
            "⟦M1⟧",
        ]:
            for invalid in ({bad + "星乃": "说明"}, {"星乃": bad + "说明"}):
                with self.subTest(bad=repr(bad)), self.assertRaises(ValueError):
                    validate_notes(invalid)

    def test_only_exact_visible_anchors(self):
        notes = {"星乃": "A", "星 乃": "B", "美嘉": "C"}
        for hidden in (
            r"\N<星乃>",
            r"￥V[星乃]",
            r"星\C[2]乃",
            "星\n乃",
            "img/星乃.png",
            '<link="id>星乃">里</link>',
            '<custom npc="id>星乃">里</custom>',
            '音声("星乃")',
            '人物["星乃"].name',
            '${npc.name("星乃")}',
            '`show("星乃")`',
            "```js\n星乃\n```",
            "<script>星乃</script>",
            'const actor = "星乃";',
            "<!--星乃-->",
        ):
            with self.subTest(hidden=hidden):
                self.assertEqual(select_notes("美嘉\n" + hidden, notes), {"美嘉": "C"})
        self.assertEqual(select_notes('<font="美嘉">星乃</font>', notes), {"星乃": "A"})
        self.assertEqual(select_notes("`星乃の鍵`", notes), {"星乃": "A"})
        self.assertFalse(select_notes("ﾐｶ", NOTES))

    def test_reject_broken_syntax_and_reset_at_visible_scene_boundaries(self):
        for text in (
            "ミカ${broken(",
            "ミカ\n\n朝",
            "ミカ\n◆◆◆\n朝",
            "ミカ\n#scene 2\n朝",
            "ミカ\n<color=red>第三章</color>\n朝",
            'ミカ\nshow("王女"',
        ):
            with self.subTest(text=text):
                self.assertFalse(select_notes(text, NOTES))
        self.assertEqual(select_notes("ミカ\n#scene 2\n【レン】朝だ。", NOTES), {"レン": "性格内向"})
        for opaque in (
            '```js\n#scene 2\nshow("王女")\n```',
            r"\N<王女>",
            "<script>\n#scene 2\n王女\n</script>",
        ):
            self.assertEqual(select_notes("ミカ\n" + opaque + "\n朝", NOTES), {"ミカ": "与莲是旧友"})

    def test_priority_ordinal_overlap_and_budget(self):
        notes = {"星野": "短名", "星野美香": "全名", "ルナ": "月", "ミカ": "团长"}
        self.assertEqual(select_notes("星野美香と星野美香", notes), {"星野美香": "全名"})
        self.assertEqual(
            list(select_notes("星野、ルナ、ミカ、星野美香", notes)), ["星野美香", "ミカ", "ルナ"]
        )
        self.assertEqual(list(select_notes("星野美香、星野", notes)), ["星野美香", "星野"])
        # A supplementary-plane character sorts before half-width kana in UTF-16.
        self.assertEqual(list(select_notes("ﾐｶﾀと😀星", {"ﾐｶﾀ": "A", "😀星": "B"})), ["😀星", "ﾐｶﾀ"])
        large = {"名" * 48: "🌙" * 64, "地" * 48: "夜" * 128}
        text = "、".join([*large, "あい", "ミカ"])
        room = 384 - len((format_notes(large) + " ｜ あい：").encode("utf-16-le")) // 2
        exact = select_notes(text, {**large, "あい": "夜" * room})
        self.assertEqual(len(format_notes(exact).encode("utf-16-le")), 384 * 2)
        too_big = select_notes(text, {**large, "あい": "夜" * (room - 1) + "😀", "ミカ": "A"})
        self.assertEqual(too_big, {**large, "ミカ": "A"})


class StoryNoteRequests(unittest.TestCase):
    def test_templates_keep_history_and_no_match_is_byte_identical(self):
        history = [("王女だ", "是王女")]
        for family, version in (
            ("galtransl", "3"),
            ("galtransl", "3.7"),
            ("galtransl", "3.8"),
            ("galtransl", "4"),
            ("sakura2", "2.0beta1"),
            ("sakura", "2.0beta1"),
            ("sakura", "1.0"),
            ("sakura", "0.8"),
        ):
            with self.subTest(family=family, version=version):
                cfg = config(
                    model_type=family,
                    model_version=version,
                    use_dict=True,
                    dict_mode="Full",
                    dict={"先生": "老师"},
                    speakers={"そう": "王女"},
                )
                original = cfg.copy()
                del original["story_notes"]
                current = dict(cfg, story_notes=NOTES)
                baseline = make_request("そう", original, history)
                self.assertEqual(make_request("そう", cfg, history), baseline)
                self.assertEqual(make_request("そう", current, history), baseline)
                messages = make_request("ミカだ", current, history)["messages"]
                self.assertEqual(messages[:-1], baseline["messages"][:-1])
                user = messages[-1]["content"]
                self.assertIn(HEADER + "ミカ：与莲是旧友\n", user)
                self.assertNotIn("不应出现", user)
                self.assertTrue(user.endswith("ミカだ"))
                if version != "0.8":
                    self.assertIn("先生->老师\n" + HEADER, user)
                if version == "2.0beta1":
                    self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user"])

    @patch("Mtool.translator.time.sleep")
    @patch("Mtool.translator.requests.Session.post")
    def test_locked_original_survives_stronger_retry_without_history(self, post, sleep):
        cfg = config(use_dict=True, dict=LOCK, story_notes=NOTES, retries=1)
        source = r"\C[2]ミカ\C[0]だ。"

        def answer(*args, **kwargs):
            text = kwargs["json"]["messages"][-1]["content"].split("中文：")[-1]
            return reply("美嘉来了。" if post.call_count == 1 else text.replace("だ", "来了"))

        post.side_effect = answer
        self.assertEqual(translate_text(source, cfg), r"\C[2]美嘉\C[0]来了。")
        self.assertEqual(post.call_count, 2)
        for user in prompts(post):
            self.assertIn(HEADER + "ミカ：与莲是旧友\n", user)
            self.assertIn("#专名 美嘉 团长", user)
            self.assertNotIn("译名不触发", user)
        self.assertNotIn(r"\C[2]", prompts(post)[1])

    @patch("Mtool.translator.requests.Session.post")
    def test_batch_responses_and_splitting_select_their_own_notes(self, post):
        cfg = config(
            model_type="galtransl",
            model_version="4",
            batch_size=2,
            use_dict=True,
            dict=LOCK,
            story_notes=NOTES,
        )
        expected = {r"\N<王女>ミカだ。": r"\N<王女>美嘉来了。", "レンだ。": "莲来了。"}
        first, second = "控制符【1】控制符【2】来了。", "莲来了。"
        response = Mock(status_code=200)
        response.json.return_value = {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": first + "\n" + second}],
                }
            ],
        }
        post.return_value = response
        data = dict.fromkeys(expected, "")
        self.assertEqual(run_data(data, dict(cfg, api_protocol="responses")), 0)
        self.assertEqual(data, expected)
        post.assert_called_once()
        payload = post.call_args.kwargs["json"]
        self.assertFalse(payload["store"])
        self.assertIn(HEADER + "ミカ：与莲是旧友 ｜ レン：性格内向\n", payload["input"][-1]["content"])
        self.assertNotIn("王女", repr(payload))
        post.reset_mock()
        post.side_effect = [reply("行数不符"), reply(first), reply(second)]
        data = dict.fromkeys(expected, "")
        self.assertEqual(run_data(data, cfg), 0)
        self.assertEqual(data, expected)
        batch, one, two = prompts(post)
        self.assertIn("ミカ：与莲是旧友 ｜ レン：性格内向", batch)
        self.assertIn("ミカ：与莲是旧友", one)
        self.assertNotIn("性格内向", one)
        self.assertIn("レン：性格内向", two)
        self.assertNotIn("与莲是旧友", two)

    @patch("Mtool.translator.requests.Session.post")
    def test_batch_cannot_carry_notes_across_a_chapter_with_history_off(self, post):
        cfg = config(batch_size=8, story_notes=NOTES)
        post.side_effect = [reply("美嘉来了。"), reply("第二章"), reply("莲来了。")]
        data = {"ミカだ。": "", "第二章": "", "レンだ。": ""}
        self.assertEqual(run_data(data, cfg), 0)
        one, chapter, two = prompts(post)
        self.assertIn("ミカ：与莲是旧友", one)
        self.assertNotIn(HEADER, chapter)
        self.assertIn("レン：性格内向", two)
        self.assertNotIn("与莲是旧友", two)

    def test_terminal_line_break_is_not_a_blank_scene(self):
        for br in ("\n", "\r", "\r\n"):
            with self.subTest(br=br):
                self.assertEqual(select_notes("ミカだ。" + br, NOTES), {"ミカ": NOTES["ミカ"]})
                self.assertEqual(select_notes("ミカだ。" + br * 2, NOTES), {})
                self.assertEqual(select_notes("ミカだ。" + br + "第二章" + br, NOTES), {})

    def test_chapter_formatting_has_the_same_batch_boundary_as_visible_text(self):
        from types import SimpleNamespace

        from Mtool.context import boundary
        from Mtool.main import _batches

        for title in ("第三章", r"\C[1]第三章\C[0]", "<color=red>第三章</color>"):
            rows = SimpleNamespace(sources=("ミカだ。", title, "レンだ。"))
            self.assertTrue(boundary(title))
            self.assertEqual(list(_batches(rows, range(3), 4, notes=True)), [[0], [1], [2]])
            self.assertEqual(select_notes("\n".join(rows.sources), NOTES), {"レン": NOTES["レン"]})
        self.assertFalse(boundary(r"\C[2]\C[0]"))
        self.assertFalse(boundary(r"\C[2]ミカだ。\C[0]"))

    @patch("Mtool.translator.requests.Session.post")
    def test_multiline_markup_does_not_turn_hidden_rows_into_note_triggers(self, post):
        cfg = config(story_notes=NOTES)
        for hidden in ("<script>\r\nミカ\r\n</script>", "<!--\nミカ\n-->", '<mod alt="\nミカ\n">'):
            with self.subTest(hidden=hidden):
                post.reset_mock()
                source = hidden + "レンだ。"
                post.side_effect = lambda *a, **kw: reply(
                    kw["json"]["messages"][-1]["content"].split("中文：")[-1]
                )
                self.assertEqual(translate_text(source, cfg), source)
                self.assertNotIn("与莲是旧友", repr(prompts(post)))
                self.assertIn("レン：性格内向", prompts(post)[-1])

    @patch("Mtool.translator.requests.Session.post")
    def test_multiline_display_and_project_isolation(self, post):
        cfg = config(use_dict=True, dict=LOCK, story_notes=NOTES)
        post.side_effect = [
            reply("控制符【1】控制符【2】来了。"),
            reply("莲来了。控制符【3】"),
            reply("美嘉走了。"),
            reply("美嘉走了。"),
        ]
        self.assertEqual(translate_text("`ミカだ。\nレンだ。`", cfg), "`美嘉来了。\n莲来了。`")
        translate_text("ミカだ。", config(story_notes={"ミカ": "村长"}))
        translate_text("ミカだ。", config())
        one, two, other, empty = prompts(post)
        self.assertIn("ミカ：与莲是旧友", one)
        self.assertNotIn("性格内向", one)
        self.assertIn("レン：性格内向", two)
        self.assertNotIn("与莲是旧友", two)
        self.assertIn("ミカ：村长", other)
        self.assertNotIn("与莲是旧友", other)
        self.assertNotIn(HEADER, empty)

    def test_standalone_cli_imports(self):
        code = (
            "from main import build_config; from translator import make_request; "
            "cfg = build_config({'story_notes': {'ミカ': '团长'}}, False); "
            "assert 'ミカ：团长' in make_request('ミカだ', cfg)['messages'][-1]['content']"
        )
        subprocess.run(
            [sys.executable, "-X", "utf8", "-c", code],
            check=True,
            cwd=Path(__file__).resolve().parents[1] / "Mtool",
        )
