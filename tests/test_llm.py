from contextlib import closing
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

TRANSLATOR = str(Path(__file__).resolve().parents[1] / "Translator++")
sys.path.insert(0, TRANSLATOR)
import llm
import manual2
sys.path.pop(0)


class TranslatorTests(unittest.TestCase):
    def test_reject_reasoning_in_translation(self):
        for content in ("<think>draft</think>译文", "草稿</THINK>你好", "译\0文"):
            with self.assertRaises(llm.TranslationError):
                llm._content({"choices": [{"message": {"content": content}}]})

    def setUp(self):
        with patch.dict(os.environ, {"LLM_MAX_TOKENS": "512", "LLM_RETRIES": "2"}):
            self.model = llm.Backend("galtransl")
        self.model.complete = Mock()
        self.addCleanup(llm._translate_checked.cache_clear)

    def test_placeholder_and_digit_restoration_across_lines(self):
        source = r"ねこ${dat[1]}1000$dat[1]\C[12]" + "\r\n" + r"いぬ\!控制符【99】"
        self.model.complete.return_value = (
            "猫控制符【1】1000控制符【2】控制符【3】\n狗控制符【4】控制符【5】"
        )
        result = llm.translate(self.model, source)
        self.assertEqual(result, source.replace("ねこ", "猫").replace("いぬ", "狗"))
        self.assertEqual(self.model.complete.call_count, 1)

    def test_control_types_and_paths_in_mixed_records(self):
        text = "img/魔法.png\r\n<color=red>薬草</color> {0} %2$04d\naudio/声.ogg"
        self.model.complete.return_value = "控制符【1】草药控制符【2】 控制符【3】 控制符【4】"
        self.assertEqual(llm.translate(self.model, text), text.replace("薬草", "草药"))
        self.model.complete.assert_called_once()
        prompt = self.model.complete.call_args.args[0]["messages"][-1]["content"]
        self.assertNotIn(".png", prompt)
        self.assertNotIn(".ogg", prompt)
        self.model.complete.return_value = "img/魔法.png"
        with self.assertRaises(llm.TranslationError):
            llm.translate(self.model, "空だ")

    def test_displaced_controls_trigger_retry_then_valid_result_is_cached(self):
        source = "あ$dat[1]\nい$dat[2]"
        self.model.complete.side_effect = [
            "甲控制符【2】\n乙控制符【1】",
            "甲控制符【3】乙控制符【4】",
            "甲控制符【5】\n乙控制符【6】",
        ]
        for _ in range(2):
            result = llm.translate(self.model, source, (), iter([{"src": "あ", "dst": "甲"}]), [])
            self.assertEqual(result, "甲$dat[1]\n乙$dat[2]")
        self.assertEqual(self.model.complete.call_count, 3)

    def test_invalid_results_never_cached(self):
        self.model.complete.side_effect = ["坏\n行"] * 3 + ["成功"]
        with self.assertRaises(llm.TranslationError):
            llm.translate(self.model, "はい")
        self.assertEqual(llm.translate(self.model, "はい"), "成功")
        self.assertEqual(llm.translate(self.model, "　ID"), "　ID")

    def test_kanji_halfwidth_and_full_dictionary(self):
        with patch.dict(os.environ, {"LLM_DICT_MODE": "Full", "LLM_DICT": '{"名前":["名字","角色"]}'}):
            model = llm.Backend("galtransl")
            model.complete = Mock(return_value="开始战斗")
            terms = llm.read_dictionary([])
        self.assertEqual(llm.translate(model, "戦闘開始", global_dicts=terms), "开始战斗")
        self.assertIn("名前->名字 #角色", model.complete.call_args.args[0]["messages"][-1]["content"])
        self.assertTrue(llm.contains_japanese("ｶﾀｶﾅ"))
        self.assertFalse(llm.contains_japanese("img/pictures/魔法.png"))

    def test_sakura_templates_and_paired_history(self):
        history = [("おはよう", "早安")]
        legacy = llm.Backend("sakura").request("はい", history, "はい->好")
        self.assertEqual(legacy["messages"][0]["role"], "system")
        self.assertIn("はい->好", legacy["messages"][-1]["content"])
        new = llm.Backend("sakura2").request("はい", history, "")
        self.assertEqual(new["messages"], [
            {"role": "user", "content": "おはよう"},
            {"role": "assistant", "content": "早安"},
            {"role": "user", "content": "将下面的日文文本翻译成中文：はい"},
        ])

    def test_gguf_worker_with_stub_llama(self):
        # 真正启动 spawn 子进程，在临时目录用模拟类代替 GPU、模型和原生库。
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "model.gguf").touch()
            (root / "llama_cpp.py").write_text(
                "import os\n"
                "class Llama:\n"
                "    def __init__(self, path, **kw):\n"
                "        self.device = os.environ['CUDA_VISIBLE_DEVICES']\n"
                "    def create_chat_completion(self, **kw):\n"
                "        return {'choices':[{'message':{'content':'gpu' + self.device}}]}\n",
                encoding="utf-8",
            )
            env = {"LLM_GGUF": str(root / "model.gguf"), "LLM_CUDA_DEVICES": "2", "LLM_PROMPT": "sakura"}
            with patch.object(sys, "path", [directory, TRANSLATOR, *sys.path]), patch.dict(os.environ, env):
                with closing(llm.create_backend()) as model:
                    self.assertEqual(model.translate("はい").get(timeout=60), "gpu2")
                    self.assertEqual(model.batch_translate([{"text": "ねこ"}, {"text": "いぬ"}]), ["gpu2", "gpu2"])
                    self.assertEqual(llm.translate(model, "はい"), "gpu2")

    def test_manual_script_keeps_source_and_existing_translations(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "input"
            source.mkdir()
            raw = "\ufeffはい=\r\nいいえ=否\r\n#comment=\r\n\r\nr:abc=\r\n"
            (source / "game.txt").write_bytes(raw.encode())
            self.model.close = Mock()
            self.model.complete.return_value = "是"
            with (patch.object(manual2, "folder", source),
                  patch.object(manual2, "output", root / "output"),
                  patch.object(manual2, "create_backend", return_value=self.model),
                  patch.object(manual2, "tqdm", lambda seq, **kw: seq)):
                manual2.main()
            self.assertEqual((source / "game.txt").read_bytes(), raw.encode())
            expected = raw.replace("はい=", "はい=是")
            self.assertEqual((root / "output" / "game.txt").read_bytes(), expected.encode())
            self.assertEqual(self.model.complete.call_count, 1)
