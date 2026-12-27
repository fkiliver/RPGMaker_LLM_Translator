import os
import unittest
from unittest.mock import patch, Mock

from Mtool import main, responses_api, translator


def completed(text):
    return {"status":"completed","output":[{"type":"message","role":"assistant",
        "content":[{"type":"output_text","text":text}]}]}


class ResponsesTests(unittest.TestCase):
    def test_complete_text_only(self):
        data = completed("完成")
        data["output"].insert(0, {"type":"message","role":"assistant","phase":"commentary",
                                  "content":[{"type":"output_text","text":"draft"}]})
        self.assertEqual(responses_api.translation(data), "完成")
        valid = completed("文本")
        for invalid in (None, [], {}, {"status":"completed","output":[]},
                        {**valid,"status":"incomplete"}, {**valid,"error":"secret"},
                        {**valid,"output":valid["output"]*2}, completed(""),completed("<think>草稿</think>译文"),
                        {**valid,"output":[{"type":"function_call"}]},
                        {**valid,"output":[{"type":"message","role":"assistant","content":[{"type":"refusal"}]}]}):
            with self.subTest(invalid=invalid):
                with self.assertRaises(responses_api.ResponseError):
                    responses_api.translation(invalid)

    def test_protocol_setting_is_explicit(self):
        self.assertEqual(main.build_config({},use_env=False)["api_protocol"],"chat_completions")
        with patch.dict(os.environ, {"LLM_PROTOCOL":"responses"},clear=True):
            self.assertEqual(main.build_config({})["api_protocol"],"responses")
            self.assertEqual(main.build_config({},use_env=False)["api_protocol"],"chat_completions")
        with self.assertRaises(ValueError):
            main.build_config({"api_protocol":"misspelled"},use_env=False)

    @patch("Mtool.translator.requests.Session.post")
    def test_validated_retry_preserves_roles_and_rejects_partial_text(self, post):
        cfg = main.build_config(dict(api_protocol="responses",model_type="sakura2",context_size=1,
                                     retries=1,max_tokens=300),use_env=False)
        post.return_value = Mock(status_code=200)
        post.return_value.json.side_effect = [completed("剑"),completed("控制符【1】剑")]
        with patch("Mtool.translator.time.sleep"):
            self.assertEqual(translator.translate_text(r"\C[1]剣",cfg,[("朝だ","早上了")]),r"\C[1]剑")
        prompts = [call.kwargs["json"]["input"][-1]["content"] for call in post.call_args_list]
        self.assertIn(r"\C[1]剣", prompts[0])
        self.assertIn("控制符【1】剣", prompts[1])
        self.assertNotIn(r"\C[1]", prompts[1])
        for call in post.call_args_list:
            body = call.kwargs["json"]
            self.assertEqual(set(body),{"model","input","store","stream","max_output_tokens"})
            self.assertEqual(body["max_output_tokens"],300)
            self.assertEqual([m["role"] for m in body["input"]],["user","assistant","user"])
        post.return_value.json.side_effect=[{**completed("部分译文"),"status":"incomplete"}]
        with self.assertRaisesRegex(translator.TranslationError,"未完成"):
            translator.translate_text("こんにちは",cfg)
        self.assertEqual(post.call_count,3)
