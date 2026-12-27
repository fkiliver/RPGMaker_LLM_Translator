"""Offline regression tests for MTool CLI, the workbench API and chat requests."""

import codecs
import csv
import json
import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

from Mtool import main
from Mtool.task_file import TaskFile
from Mtool.translator import TranslationError, make_request, translate_text


def config(**kwargs):
    return main.build_config({"retries": 0, **kwargs}, use_env=False)


def reply(text, reason="stop", status=200):
    response = Mock(status_code=status)
    response.json.return_value = {
        "choices": [{"message": {"content": text}, "finish_reason": reason}]
    }
    return response


class TestMtoolCLI(unittest.TestCase):
    @patch("Mtool.main.main")
    @patch("builtins.print")
    def test_help_and_unknown_switches_do_not_run_translation(self, output, run):
        for option in ("--help", "-h", "/?"):
            self.assertEqual(main.cli(argv=[option]), 0)
        self.assertEqual(main.cli(argv=["--unrecognized"]), 2)
        run.assert_not_called()
        run.return_value = 0
        self.assertEqual(main.cli(argv=[]), 0)
        run.assert_called_once_with(False)


class TestMtoolRequests(unittest.TestCase):
    @patch("Mtool.translator.requests.Session.post")
    def test_rich_text_arguments_and_inserted_paths(self, post):
        source = "<color=#ff0>薬草</color> {0:N1} %2$04d"
        correct = source.replace("薬草", "草药")
        post.return_value = reply(correct)
        self.assertEqual(translate_text(source, config()), correct)
        for result in (correct.replace("{0:N1}", "{0}"), correct.replace("%2$04d", "%2$05d"),
                       correct.replace("#ff0", "#ffa"), "img/草药.png"):
            with self.subTest(result=result), self.assertRaises(TranslationError):
                post.return_value = reply(result)
                translate_text(source, config())

    @patch("Mtool.translator.requests.Session.post", autospec=True)
    def test_workbench_does_not_inherit_proxy_or_netrc(self, post):
        post.return_value = reply("小猫")
        translate_text("猫", config())
        self.assertFalse(post.call_args.args[0].trust_env)
        with patch.dict(os.environ, clear=True):
            translate_text("猫", main.build_config({}))
        self.assertTrue(post.call_args.args[0].trust_env)

    def test_config_legacy_and_env(self):
        self.assertEqual(config(model_type="Sgaltransl")["model_type"], "galtransl")
        values = {
            "LLM_PROMPT": "sakura2", "LLM_TIMEOUT": "2.5", "LLM_HISTORY": "2",
            "LLM_ENDPOINT": "http://127.0.0.1:12345/v1/chat/completions",
            "LLM_API_KEY": "test-only", "LLM_MODEL": "server-alias", "LLM_WORKERS": "2",
        }
        with patch.dict(os.environ, values):
            cfg = main.build_config({})
            self.assertNotIn("api_key", config())
        self.assertEqual(cfg["context_size"], 2)
        self.assertEqual(cfg["max_workers"], 2)
        with patch("Mtool.translator.requests.Session.post", return_value=reply("你好")) as post:
            self.assertEqual(translate_text("こんにちは", cfg), "你好")
        self.assertEqual(post.call_args.args[0], values["LLM_ENDPOINT"])
        params = post.call_args.kwargs
        self.assertEqual(params["timeout"], 2.5)
        self.assertFalse(params["allow_redirects"])
        self.assertEqual(params["headers"], {"Authorization": "Bearer test-only"})
        self.assertEqual(params["json"]["model"], "server-alias")
        self.assertEqual(len(params["json"]["messages"]), 1)
        self.assertNotIn("test-only", str(params["json"]))

    def test_templates_history_and_glossary(self):
        cfg = config(use_dict=True, dict={"花": ["小花", "女"], "海": "大海"})
        history = (("さようなら", "再见"),)
        for version in ("3", "3.7", "3.8", "4"):
            req = make_request("花だ", dict(cfg, model_version=version), history)
            self.assertEqual((req["temperature"], req["top_p"]), (0.3, 0.8))
            user = req["messages"][-1]["content"]
            self.assertIn("历史翻译：再见", user)
            self.assertIn("花->小花 #女", user)
            self.assertNotIn("大海", user)
            self.assertTrue(user.endswith("\n花だ"))
        cfg.update(model_type="sakura", model_version="2.0beta1", dict_mode="Full")
        msgs = make_request("花だ", cfg, history)["messages"]
        self.assertEqual([m["role"] for m in msgs], ["user", "assistant", "user"])
        self.assertEqual([m["content"] for m in msgs[:2]], ["さようなら", "再见"])
        self.assertIn("海->大海", msgs[-1]["content"])

    def test_invalid_configuration(self):
        for setting in ({"timeout": 0}, {"endpoint": []}, {"max_workers": 0}, {"batch_size": -1},
                        {"endpoint": "http://user@localhost"}, {"api_key": "two\nlines"}):
            with self.subTest(setting=setting), self.assertRaises(ValueError):
                config(**setting)

    @patch("Mtool.translator.time.sleep")
    @patch("Mtool.translator.requests.Session.post")
    def test_bounded_retry_for_transport_and_truncation(self, post, sleep):
        post.side_effect = [requests.Timeout(), reply("", status=429), reply("半", "length"), reply("完成")]
        self.assertEqual(translate_text("できた", config(retries=3)), "完成")
        self.assertEqual(post.call_count, 4)
        self.assertEqual(post.call_args.kwargs["json"]["frequency_penalty"], 0.8)
        self.assertEqual(sleep.call_count, 3)
        post.side_effect = [reply("", status=401)]
        with self.assertRaisesRegex(TranslationError, "401"):
            translate_text("こんにちは", config(retries=2))

    @patch("Mtool.translator.requests.Session.post")
    def test_no_silent_invalid_replies(self, post):
        malformed = reply("text")
        malformed.json.return_value = {"choices": []}
        for response in [malformed, reply(None), reply(" "), reply("半", "length"),
                         reply("错\n行"), reply("<think>..."), reply("你好", status=302)]:
            post.return_value = response
            with self.assertRaises(TranslationError):
                translate_text("こんにちは", config())

    @patch("Mtool.translator.requests.Session.post")
    def test_preserves_line_breaks_spacing_and_resource_paths(self, post):
        source = "　おはよう！\t\r\n\nimg/pictures/空\rボイス.jpeg\nEnglish\n\\C[1]満月\\C[0]"
        post.side_effect = [reply("早安！"), reply(r"\C[1]满月\C[0]")]
        result = translate_text(source, config())
        self.assertEqual(result, source.replace("おはよう", "早安").replace("満月", "满月"))
        self.assertEqual(post.call_count, 2)
        self.assertIn("！", post.call_args_list[0].kwargs["json"]["messages"][-1]["content"])

    @patch("Mtool.translator.requests.Session.post")
    def test_halfwidth_kana_changes_only_model_text(self, post):
        source = r"\N[ﾐｶ]ｶﾞｰﾙとﾊﾟﾝＡ１！"
        path = "img/pictures/ﾐｶ.png"
        data = {source: "", path: ""}
        cfg = config(use_dict=True, dict={"ｶﾞｰﾙ": "女孩", "ガール": "其他"})
        post.return_value = reply("控制符【1】女孩和面包Ａ１！")
        self.assertEqual(main.run_data(data, cfg), 0)
        self.assertEqual(data, {source: r"\N[ﾐｶ]女孩和面包Ａ１！", path: path})
        post.assert_called_once()
        prompt = post.call_args.kwargs["json"]["messages"][-1]["content"]
        self.assertTrue(prompt.endswith("控制符【1】ガールとパンＡ１！"))
        self.assertNotIn("ﾐｶ", prompt)
        self.assertIn("ｶﾞｰﾙ->女孩", prompt)
        self.assertNotIn("其他", prompt)

    @patch("Mtool.translator.requests.Session.post")
    def test_halfwidth_kana_in_batch_preserves_source_keys(self, post):
        data = {"遠景の画像ﾌｧｲﾙ名": "", "再生中BGMﾌｧｲﾙ名": ""}
        post.return_value = reply("远景图片文件名\n正在播放的BGM文件名")
        self.assertEqual(main.run_data(data, config(batch_size=2)), 0)
        post.assert_called_once()
        prompt = post.call_args.kwargs["json"]["messages"][-1]["content"]
        self.assertTrue(prompt.endswith("遠景の画像ファイル名\n再生中BGMファイル名"))
        self.assertEqual(data, {"遠景の画像ﾌｧｲﾙ名": "远景图片文件名", "再生中BGMﾌｧｲﾙ名": "正在播放的BGM文件名"})

    @patch("Mtool.translator.requests.Session.post")
    def test_multiline_history_is_local_and_bounded(self, post):
        history = [("前", "之前"), ("朝", "早晨")]
        post.side_effect = [reply("女孩"), reply("午饭"), reply("晚饭")]
        source = "ｶﾞｰﾙ\r\n\nimg/ﾐｶ.png\r昼食\n夕食"
        result = translate_text(source, config(context_size=2, model_type="sakura2"), history)
        self.assertEqual(result, "女孩\r\n\nimg/ﾐｶ.png\r午饭\n晚饭")
        self.assertEqual(history, [("前", "之前"), ("朝", "早晨")])
        prompts = [call.kwargs["json"]["messages"] for call in post.call_args_list]
        self.assertEqual([[m["content"] for m in p[:-1]] for p in prompts], [
            ["前", "之前", "朝", "早晨"], ["朝", "早晨", "ガール", "女孩"], ["ガール", "女孩", "昼食", "午饭"],
        ])

    @patch("Mtool.translator.requests.Session.post")
    def test_multiline_history_is_opt_in(self, post):
        for size in (0, 1):
            post.side_effect = [reply("早晨"), reply("中午")]
            translate_text("朝\n昼", config(context_size=size))
            prompt = post.call_args.kwargs["json"]["messages"][-1]["content"]
            self.assertEqual("历史翻译：早晨" in prompt, bool(size))

    @patch("Mtool.translator.requests.Session.post")
    def test_legacy_usage_fallback_and_explicit_stop(self, post):
        post.return_value = reply("小猫", reason=None)
        body = post.return_value.json.return_value
        body["usage"] = {"completion_tokens": 512}
        with self.assertRaises(TranslationError):
            translate_text("猫", config())
        body["choices"][0]["finish_reason"] = "stop"
        self.assertEqual(translate_text("猫", config()), "小猫")

    @patch("Mtool.translator.requests.Session.post")
    def test_multiline_entry_never_saves_partial_translation(self, post):
        source = "猫\r\n犬\nimg/空.png"
        data = {source: source}
        post.side_effect = [reply("小猫"), reply(None)]
        self.assertEqual(main.run_data(data, config()), 1)
        self.assertEqual(data[source], source)
        self.assertEqual(post.call_count, 2)

    @patch("Mtool.translator.requests.Session.post")
    def test_bad_batch_retries_individually_and_failed_line_retains_original(self, post):
        data = {"猫": "猫", r"\N[1]元気？": None, "犬": ""}
        post.side_effect = [reply("漏行"), reply("小猫"), reply("你好"), reply("小狗")]
        errors = []
        count = main.run_data(data, config(batch_size=8), on_error=lambda i, e: errors.append(i))
        self.assertEqual((count, errors), (1, [2]))
        self.assertEqual(data, {"猫": "小猫", r"\N[1]元気？": None, "犬": "小狗"})
        self.assertEqual(post.call_count, 4)

    @patch("Mtool.translator.requests.Session.post")
    def test_successful_batch_uses_one_request(self, post):
        data = {"猫": "", "犬": ""}
        post.return_value = reply("小猫\n小狗")
        self.assertEqual(main.run_data(data, config(batch_size=8)), 0)
        self.assertEqual(list(data.values()), ["小猫", "小狗"])
        post.assert_called_once()

    @patch("Mtool.translator.requests.Session.post")
    def test_context_is_deterministic_and_does_not_cross_lanes(self, post):
        def do_post(url, json, **kwargs):
            prompt = json["messages"][-1]["content"]
            return reply("译" + prompt.splitlines()[-1])

        post.side_effect = do_post
        data = {"甲": "旧译", "乙": "", "丙": "", "丁": ""}
        main.run_data(data, config(context_size=1, max_workers=2))
        prompts = [c.kwargs["json"]["messages"][-1]["content"] for c in post.call_args_list]
        by_key = {p[-1]: p for p in prompts}
        self.assertIn("历史翻译：旧译", by_key["乙"])
        self.assertNotIn("历史翻译", by_key["丙"])
        self.assertIn("历史翻译：译丙", by_key["丁"])


class TestMtoolFiles(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "ManualTransFile.json"

    @patch("Mtool.translator.requests.Session.post")
    def test_out_of_order_failure_recovery_and_backup(self, post):
        self.path.write_text('{"猫":"猫","犬":"","月":"手工译文","海":"海"}', encoding="utf-8-sig")
        original = self.path.read_bytes()
        later_completed = threading.Event()

        def do_post(url, json, **kwargs):
            text = json["messages"][-1]["content"].splitlines()[-1]
            if text == "猫":
                if not later_completed.wait(timeout=5):
                    raise AssertionError("second worker not scheduled")
                return reply("", status=500)
            return reply({"犬": "小狗", "海": "海"}[text])

        post.side_effect = do_post
        count = main.run_task(
            self.path, config(max_workers=2, save_frequency=1, last_processed=999),
            on_result=lambda *_: later_completed.set(),
        )
        self.assertEqual(count, 1)
        self.assertEqual(json.loads(self.path.read_bytes()), {"猫": "猫", "犬": "小狗", "月": "手工译文", "海": "海"})
        self.assertTrue(self.path.read_bytes().startswith(codecs.BOM_UTF8))
        post.reset_mock()
        post.side_effect = [reply("小猫")]
        self.assertEqual(main.run_task(self.path, config(max_workers=3)), 0)
        self.assertEqual(json.loads(self.path.read_bytes())["猫"], "小猫")
        self.assertEqual(Path(str(self.path) + ".mtool.bak").read_bytes(), original)
        self.assertEqual(main.run_task(self.path, config()), 0)
        post.assert_called_once()

    @patch("Mtool.translator.requests.Session.post")
    def test_cancel_after_first_result_saves_completed_only(self, post):
        self.path.write_text('{"猫":"猫","犬":""}', encoding="utf-8")
        updates = []
        post.return_value = reply("小猫")
        main.run_task(
            self.path, config(), on_progress=lambda *args: updates.append(args),
            cancelled=lambda: bool(updates and updates[-1][0] >= 1),
        )
        self.assertEqual(updates[-1], (1, 2, 0))
        self.assertEqual(json.loads(self.path.read_bytes()), {"猫": "小猫", "犬": ""})
        post.assert_called_once()

    @patch("Mtool.translator.requests.Session.post")
    def test_csv_preserves_text_fields_duplicate_rows_and_newlines(self, post):
        path = self.root / "strings.csv"
        values = [
            ["Original Text", "Machine translation", "ID", "Extra"],
            ["猫", "人工", "001", "NA"], ["猫", "", "002", "a,\r\nb"], ["", "", "", ""],
        ]
        with path.open("w", encoding="utf-8-sig", newline="") as out:
            csv.writer(out).writerows(values)
        post.return_value = reply("小猫")
        self.assertEqual(main.run_task(path, config()), 0)
        values[2][1] = "小猫"
        with path.open(encoding="utf-8-sig", newline="") as out:
            self.assertEqual(list(csv.reader(out)), values)
        post.assert_called_once()

    def test_invalid_json_and_concurrent_edits_do_not_get_overwritten(self):
        self.path.write_text('{"猫": "", "猫": "译文"}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "重复键"):
            TaskFile(self.path)
        self.path.write_text('{"猫": ""}', encoding="utf-8")
        task = TaskFile(self.path)
        task.record(0, "猫")
        self.path.write_text('{"猫": "手工"}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "修改"):
            task.save()
        self.assertEqual(json.loads(self.path.read_bytes()), {"猫": "手工"})
        self.assertFalse(task.progress.exists())

    def test_failed_replace_never_advances_checkpoint(self):
        original = b'{"a":""}'
        self.path.write_bytes(original)
        task = TaskFile(self.path)
        task.record(0, "a")
        real_replace = os.replace

        def fail_output(src, target):
            if target == self.path:
                raise OSError("simulated write failure")
            real_replace(src, target)

        with patch("Mtool.task_file.os.replace", side_effect=fail_output), self.assertRaises(OSError):
            task.save()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(task.progress.exists())
        self.assertEqual(len(list(self.root.iterdir())), 2)
