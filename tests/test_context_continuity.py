"""Only completed dialogue in the current scene can reach a model request."""

import unittest
from unittest.mock import Mock, patch

from Mtool import main, translator
from Mtool.context import Window


def config(**overrides):
    return main.build_config({"context_size": 3, "context_mode": "smart",
                              "model_type": "sakura2", "retries": 0, **overrides}, use_env=False)


def reply(content):
    response = Mock(status_code=200)
    response.json.return_value = {"choices": [{"message": {"content": content}}]}
    return response


def histories(post):
    return [[m["content"] for m in call.kwargs["json"]["messages"][:-1]]
            for call in post.call_args_list]


class HistoryContinuityTests(unittest.TestCase):
    def test_projection_does_not_teach_a_missing_object_to_the_next_turn(self):
        win = Window(4, "smart")
        win.add("「朝だ」", "「早晨」")
        source = 'ミカ、音声("オリオ")を聞いて。'
        self.assertEqual(win.for_text(source), (("「朝だ」", "「早晨」"),))
        win.add(source, '听到美嘉和音声("オリオ")后。')
        win.add('人物[ "カナ" ].get(2)を表示します。', '显示人物[ "カナ" ].get(2)。')
        win.add('今はvoice.get(2).再生("始まり")を聞いた。', '刚才听了voice.get(2).再生("始まり")。')
        win.add("「待って、私を見て」", "「等一下，看我」")
        self.assertEqual(win.for_text("「次」"), (("「朝だ」", "「早晨」"), ("「待って、私を見て」", "「等一下，看我」")))

    def test_formatting_does_not_turn_a_complete_word_into_a_case_particle(self):
        win = Window(3, "smart")
        win.add(r"「\C[3]とても静かだ」", r"「\C[3]很安静」")
        win.add(r"「\C[4]がんばってね！」", r"「\C[4]加油！」")
        self.assertEqual(win.for_text("「次」"), (("「 とても静かだ」", "「 很安静」"),
                                              ("「 がんばってね！」", "「 加油！」")))

    @patch("Mtool.translator.requests.Session.post")
    def test_short_replies_keep_speaker_context_but_never_send_label(self, post):
        source = r"\N<係員>うん"
        target = r"\N<係員>嗯"
        win = Window(4, "smart")
        win.add("「出発だ」", "「出发吧」")
        self.assertEqual(win.for_text(source), (("「出発だ」", "「出发吧」"),))
        win.add(source, target)
        for question in ("セーブしますか？", "ゲームを終了しますか？", "タイトル画面に戻りますか？"):
            self.assertFalse(win.for_text(question))
            win.add(question, "确认吗？")
        win.add("【ミカ】まだ", "【美嘉】还没")
        expected = (("「出発だ」", "「出发吧」"), ("うん", "嗯"), ("【ミカ】まだ", "【美嘉】还没"))
        self.assertEqual(win.for_text("ちょっと、"), expected)
        self.assertFalse(win.for_text("設定"))
        self.assertFalse(win.for_text(r"\N[1]設定"))
        post.return_value = reply("「好」")
        translator.translate_text("「いいよ」", config(), expected, selected_history=True)
        self.assertEqual(histories(post), [[s for pair in expected for s in pair]])
        self.assertNotIn("係員", repr(post.call_args_list))

    @patch("Mtool.translator.requests.Session.post")
    def test_multiline_speaker_source_and_translations_are_paired(self, post):
        post.side_effect = [reply("控制符【1】嗯"), reply("「是吗？」")]
        translator.translate_text("\\N<係員>うん\n「本当？」", config())
        self.assertEqual(histories(post), [[], ["うん", "嗯"]])
        self.assertNotIn("係員", repr(post.call_args_list))

    def test_selected_history_still_validates_code_shape_budget_and_scenes(self):
        pairs = [("旧", "以前"), ("#scene 5", ""), ("あ", "啊"), (r"\V[2]うん", "嗯"),
                 ("台詞", "<think>错误"), ("長い", "太长" * 32)]
        win = Window.from_config(config(context_chars=16), pairs, selected=True)
        self.assertEqual(win.for_text("「次」"), (("あ", "啊"),))

    def test_smart_scene_in_completed_skipped_or_failed_records(self):
        for marker in ("#scene 3", "[Map 04]", "", "◆◆◆", r"\C[1]第２章\C[0]"):
            with self.subTest(marker=marker):
                win = Window(3, "smart")
                win.add("「昔」", "「从前」")
                src = f"「春」\r\n{marker}\n「夏」"
                dst = f"「春天」\r\n{marker}\n「夏天」"
                win.add(src, dst)
                self.assertEqual(win.for_text("「秋」"), (("「夏」", "「夏天」"),))
                for failed in (None, src, "「缺少行」"):
                    win.add("「春」", "「春天」")
                    win.add(src, failed)
                    self.assertFalse(win.for_text("「秋」"))

    def test_code_lines_cannot_reset_or_enter_history(self):
        win = Window(3, "smart")
        win.add("「雨だ」", "「下雨」")
        script = '```js\n#scene 5\n\nf("秘密");\n```'
        win.add(f'{script}\n「夜だ」', f'{script}\n「夜晚」')
        self.assertEqual(win.for_text("「次」"), (("「雨だ」", "「下雨」"), ("「夜だ」", "「夜晚」")))
        self.assertNotIn("秘密", repr(win.entries))

    def test_duplicate_replaces_in_place_without_evicting_an_unrelated_turn(self):
        win = Window(3)
        for pair in (("春", "春天"), ("夏", "夏天"), ("秋", "秋天"), ("夏", "夏日")):
            win.add(*pair)
        self.assertEqual(win.for_text("冬"), (("春", "春天"), ("秋", "秋天"), ("夏", "夏日")))
        self.assertEqual(win.for_text("夏"), (("春", "春天"), ("秋", "秋天")))

    def test_latin_display_name_is_not_a_script(self):
        win = Window(4, "smart")
        win.add("「`星乃`」", "「`Hoshino`」")
        self.assertEqual(win.for_text("「次」"), (("「 星乃 」", "「 Hoshino 」"),))

    @patch("Mtool.translator.requests.Session.post")
    def test_sakura_keeps_original_speaker_in_multiline_history(self, post):
        source = '星乃「雨だ」\n「星乃」\n「次だよ」'
        cfg = config(use_dict=True, dict={"星乃": ["星野", "角色", "lock"]})
        post.side_effect = [reply('控制符【1】「下雨了」'), reply("「接下来」")]
        self.assertEqual(translator.translate_text(source, cfg), '星野「下雨了」\n「星野」\n「接下来」')
        self.assertEqual(histories(post), [[], ["星乃「雨だ」", "星野「下雨了」", "「星乃」", "「星野」"]])

    @patch("Mtool.translator.requests.Session.post")
    def test_open_and_close_display_ticks_can_be_in_separate_requests(self, post):
        source = '`「朝だ」\n「昼だ」`\n「夜だ」'
        post.side_effect = [reply('控制符【1】「早晨」'), reply("「中午」控制符【2】"), reply("「晚上」")]
        self.assertEqual(translator.translate_text(source, config()), '`「早晨」\n「中午」`\n「晚上」')
        self.assertEqual(histories(post), [[], ["「朝だ」", "「早晨」"],
                                            ["「朝だ」", "「早晨」", "「昼だ」", "「中午」"]])

    @patch("Mtool.translator.requests.Session.post")
    def test_scene_boundaries_apply_inside_record_and_to_next_worker_turn(self, post):
        for marker in ("#scene 2", "", "◆◆◆"):
            with self.subTest(marker=marker):
                post.reset_mock()
                source = "「朝だ」\r\n" + marker + "\n「夜だ」"
                data = {"「昨日」": "「昨天」", source: "", "「明日」": ""}
                post.side_effect = [reply("「早晨」"), reply("「晚上」"), reply("「明天」")]
                self.assertEqual(main.run_data(data, config(max_workers=3, batch_size=8)), 0)
                self.assertEqual(histories(post), [["「昨日」", "「昨天」"], [], ["「夜だ」", "「晚上」"]])

    @patch("Mtool.translator.requests.Session.post")
    def test_batch_fallback_excludes_failures_and_current_line(self, post):
        # The first response loses a row, then one individual retry fails. Neither
        # can become a translation example and the remaining item still has a turn.
        data = {"「昨日」": "「昨天」", "「朝」": "", "「昼」": "", "「夜」": ""}
        post.side_effect = [reply("合并了"), reply("「早晨」"), reply(""), reply("「晚上」")]
        self.assertEqual(main.run_data(data, config(batch_size=3, context_size=1)), 1)
        self.assertEqual(data["「昼」"], "")
        self.assertEqual(histories(post)[-1], ["「朝」", "「早晨」"])

    @patch("Mtool.translator.requests.Session.post")
    def test_batch_retry_keeps_context_after_identical_dialogue(self, post):
        data = {"「朝だ」":"「早晨」", "「同文」":"", "「昼だ」":""}
        post.side_effect = [reply("合并了"), reply("「同文」"), reply("「中午」")]
        self.assertEqual(main.run_data(data, config(batch_size=2, context_size=1)), 0)
        self.assertEqual(histories(post)[-1], ["「朝だ」", "「早晨」"])

    @patch("Mtool.translator.requests.Session.post")
    def test_failure_after_scene_break_keeps_no_partial_turn(self, post):
        data = {"「晴れ」":"「晴天」", "「朝だ」\n#scene 2\n「昼だ」":"", "「夜だ」":""}
        post.side_effect = [reply("「早晨」"), reply(""), reply("「晚上」")]
        self.assertEqual(main.run_data(data, config(max_workers=4)), 1)
        self.assertEqual(histories(post), [["「晴れ」", "「晴天」"], [], []])
