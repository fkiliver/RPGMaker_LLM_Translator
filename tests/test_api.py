"""通过 ASGI 和内存 HTTP 上游验证完整 Translator++ 接口，无需模型和端口。"""

from contextlib import asynccontextmanager
from functools import partial
import asyncio
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Translator++"))
import api
sys.path.pop(0)


def batch(rows):
    return {"messages": [
        {"role": "system", "content": ""},
        {"role": "user", "content": json.dumps(rows)},
    ]}


def response(text, reason="stop"):
    return httpx.Response(200, json={"choices": [
        {"message": {"content": text}, "finish_reason": reason}
    ]})


class APITests(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def client(self, handler, **options):
        env = dict(LLM_ENDPOINT="http://localhost:9876/v1/chat/completions",
                   LLM_API_KEY="test-credential", LLM_MODEL="test-model",
                   LLM_TIMEOUT="7", LLM_MAX_TOKENS="300", LLM_WORKERS="1")
        env.update(options)
        factory = partial(httpx.Client, transport=httpx.MockTransport(handler))
        transport = httpx.ASGITransport(app=api.app)
        with patch.dict(os.environ, env, clear=True), patch.object(httpx, "Client", factory):
            async with api.lifespan(api.app):
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    yield client

    async def test_empty_or_invalid_batch_does_not_infer(self):
        async with self.client(lambda _: self.fail("unexpected model request")) as client:
            self.assertEqual((await client.get("/health")).json(),
                             {"status": "ok", "backend": "http", "prompt": "galtransl"})
            result = await client.post("/v1/chat/completions", json=batch([]))
            self.assertEqual(result.json()["choices"][0]["message"]["content"], "[]")
            for body in ({}, batch("string"), batch([3]), {"messages": [{"content": "{bad"}]}):
                result = await client.post("/v1/chat/completions", json=body)
                self.assertEqual(result.status_code, 422)
            result = await client.post("/v1/chat/completions", content=json.dumps(batch(["はい"])))
            self.assertIn(result.status_code, (415, 422))
            result = await client.get("/", params={"text": "はい"}, headers={"origin": "http://other"})
            self.assertEqual(result.status_code, 403)

    async def test_http_parameters_sg_tags_terms_and_history_isolation(self):
        prompts = []

        def model(request):
            self.assertEqual(str(request.url), "http://localhost:9876/v1/chat/completions")
            self.assertEqual(request.headers["Authorization"], "Bearer test-credential")
            self.assertEqual(request.extensions["timeout"]["read"], 7)
            body = json.loads(request.content)
            self.assertEqual(body["model"], "test-model")
            self.assertEqual(body["max_tokens"], 300)
            self.assertEqual((body["temperature"], body["top_p"]), (0.3, 0.8))
            self.assertFalse(body["stream"])
            prompt = body["messages"][-1]["content"]
            prompts.append(prompt)
            return response({"ねこ": "猫", "いぬ": "狗", "さかな": "鱼"}[prompt.splitlines()[-1]])

        async with self.client(model, LLM_DICT='{"ねこ":["猫","动物"],"とり":"鸟"}') as client:
            result = await client.post("/v1/chat/completions", json=batch(["ねこ", "いぬ", "", "ID"]))
            self.assertEqual(json.loads(result.json()["choices"][0]["message"]["content"]), ["猫", "狗", "", "ID"])
            self.assertIn("ねこ->猫 #动物", prompts[0])
            self.assertNotIn("とり", prompts[0])
            self.assertIn("历史翻译：猫", prompts[1])
            result = await client.post("/v1/chat/completions", json=batch(["<SG名:さかな><SG変数>"]))
            self.assertEqual(json.loads(result.json()["choices"][0]["message"]["content"]), ["<SG名:鱼><SG変数>"])
            self.assertNotIn("历史翻译", prompts[2])
            self.assertNotIn("SG", prompts[2])

    async def test_sg_nested_call_and_locked_name(self):
        requests = []

        def model(request):
            prompt = json.loads(request.content)["messages"][-1]["content"]
            requests.append(prompt)
            return response(prompt.splitlines()[-1].replace("だよ", "哦"))

        async with self.client(model, LLM_HISTORY_MODE="smart", LLM_WORKERS="3",
                               LLM_DICT='{"星乃":["星野","角色","lock"]}') as client:
            source = '<SG文:星乃「${level > 2 ? fn(`月${x}`) : 0}だよ」>'
            result = await client.post("/v1/chat/completions", json=batch([source,"「次だよ」"]))
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(json.loads(result.json()["choices"][0]["message"]["content"]),
                             [source.replace("星乃","星野").replace("だよ","哦"),"「次哦」"])
            self.assertEqual(len(requests),2)
            self.assertNotIn("level",str(requests))
            self.assertIn("历史翻译：星野",requests[1])

    async def test_sg_fields_are_projected_before_smart_history(self):
        prompts = {}

        def model(request):
            prompt = json.loads(request.content)["messages"][-1]["content"]
            source = prompt.splitlines()[-1]
            prompts[source] = prompt
            return response(source.replace("朝", "早晨").replace("昼", "午后").replace("夜", "晚上"))

        async with self.client(model, LLM_HISTORY_MODE="smart", LLM_WORKERS="4") as client:
            row = '<SG設定:設定><SG文:「昼」><SG文:#scene 2><SG文:「夜」>'
            original = ["「朝」", "<SGフラグ>", row, "「次」"]
            result = await client.post("/v1/chat/completions", json=batch(original))
            self.assertEqual(result.status_code, 200, result.text)
            rows = json.loads(result.json()["choices"][0]["message"]["content"])
            self.assertEqual(rows[2], row.replace("昼", "午后").replace("夜", "晚上"))
            self.assertNotIn("历史翻译", prompts["設定"])
            self.assertIn("历史翻译：「早晨」", prompts["「昼」"])
            self.assertNotIn("历史翻译", prompts["「夜」"])
            self.assertIn("历史翻译：「晚上」", prompts["「次」"])
            self.assertNotIn("午后", prompts["「次」"])

    async def test_smart_story_notes_are_projected_before_logical_lines(self):
        prompts = []

        def echo(request):
            user = json.loads(request.content)["messages"][-1]["content"]
            prompts.append(user)
            return response(user.split("简体中文：\n")[-1])

        async with self.client(echo, LLM_HISTORY_MODE="smart", LLM_RETRIES="0") as client:
            api.app.state.backend.story_notes = {"ミカ": "隐藏信息", "レン": "团长", "星乃": "店主"}
            text = "`星乃だ。\nおはよう。`\n<script>\r\nミカ\r\n</script>レンだ。"
            result = await client.get("/", params={"text": text})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json(), text)
            self.assertIn("星乃：店主", prompts[0])
            self.assertNotIn("隐藏信息", repr(prompts))
            self.assertIn("レン：团长", prompts[-1])

    async def test_sg_does_not_split_templates_or_publish_invalid_cache(self):
        answers = iter(["猫>", "猫>", "小猫", "控制符【1】月 > 星控制符【2】"])
        prompts = []

        def model(request):
            prompts.append(json.loads(request.content)["messages"][-1]["content"])
            return response(next(answers))

        async with self.client(model, LLM_RETRIES="0") as client:
            # A literal '>' is legal in ordinary text. An SG value requires stricter validation.
            plain = await client.get("/", params={"text": "ねこ"})
            self.assertEqual(plain.json(), "猫>")
            field = "<SG文:ねこ>"
            bad = await client.get("/", params={"text": field})
            self.assertEqual(bad.status_code, 502)
            good = await client.get("/", params={"text": field})
            self.assertEqual(good.json(), "<SG文:小猫>")
            quoted = await client.get("/", params={"text": "外側<SG文:`月 > 星`>"})
            self.assertEqual(quoted.json(), "外側<SG文:`月 > 星`>")
            self.assertEqual(len(prompts), 4)
            self.assertNotIn("外側", str(prompts))

    async def test_sg_rejects_broken_nesting_before_inference(self):
        async with self.client(lambda _: self.fail("unexpected model request")) as client:
            for source in ("<SG文:猫<SG文:犬>>", "<SG文:猫><SG次:犬", "<SG未完"):
                result = await client.post("/v1/chat/completions", json=batch(["", source]))
                self.assertEqual(result.status_code, 502)
                self.assertIn("第 2 行", result.json()["detail"])
                self.assertNotIn(source, result.text)
            scripts = ['`fn("<SG文:猫>")`', '<SG文:${fn("猫>犬")}>', "```js\nshow('月')\n```"]
            result = await client.post("/v1/chat/completions", json=batch(scripts))
            self.assertEqual(json.loads(result.json()["choices"][0]["message"]["content"]), scripts)

    async def test_smart_multiline_scene_and_simultaneous_requests(self):
        prompts = []

        def model(request):
            prompt = json.loads(request.content)["messages"][-1]["content"]
            prompts.append(prompt)
            line = prompt.splitlines()[-1]
            if line == "「同じ」":
                return response("「早」" if "早晨" in prompt else "「晚」")
            return response(line.replace("朝", "早晨").replace("夜", "晚上").replace("夢", "做梦"))

        async with self.client(model, LLM_HISTORY_MODE="smart", LLM_WORKERS="2") as client:
            a, b = await asyncio.gather(*[
                client.post("/v1/chat/completions", json=batch([first, "「同じ」"]))
                for first in ["「朝」", "「夜」"]
            ])
            for result, expected in [(a, "「早」"), (b, "「晚」")]:
                self.assertEqual(json.loads(result.json()["choices"][0]["message"]["content"])[1], expected)
            source = "「朝」\r\n#scene 2\n「夢」"
            result = await client.get("/", params={"text": source})
            self.assertEqual(result.json(), "「早晨」\r\n#scene 2\n「做梦」")
            self.assertNotIn("历史翻译", prompts[-1])

    async def test_order_and_completed_group_context(self):
        prompts = {}

        def model(request):
            prompt = json.loads(request.content)["messages"][-1]["content"]
            word = prompt.splitlines()[-1]
            prompts[word] = prompt
            return response({"あ": "甲", "い": "乙", "う": "丙"}[word])

        async with self.client(model, LLM_WORKERS="2", LLM_HISTORY="1") as client:
            result = await client.post("/v1/chat/completions", json=batch(["あ", "い", "う"]))
            self.assertEqual(json.loads(result.json()["choices"][0]["message"]["content"]), ["甲", "乙", "丙"])
            self.assertNotIn("历史翻译", prompts["い"])
            self.assertIn("历史翻译：乙", prompts["う"])
            self.assertNotIn("甲", prompts["う"])

    async def test_structural_error_aborts_whole_batch(self):
        calls = []

        def model(request):
            calls.append(request)
            return response("缺少控制符")

        async with self.client(model, LLM_RETRIES="1") as client:
            result = await client.post("/v1/chat/completions", json=batch(["", "こんにちは$dat[1]"]))
            self.assertEqual(result.status_code, 502)
            self.assertIn("第 2 行", result.json()["detail"])
            self.assertNotIn("こんにちは", result.text)
            self.assertEqual(len(calls), 2)

    async def test_upstream_errors_do_not_leak_body_or_credentials(self):
        def timeout(request):
            raise httpx.ReadTimeout("secret", request=request)

        for handler in (
            timeout, lambda _: httpx.Response(401, text="secret"),
            lambda _: httpx.Response(200, text="not json"),
            lambda _: httpx.Response(200, json={"choices": []}),
            lambda _: response("secret", "length"), lambda _: response(None),
        ):
            async with self.client(handler) as client:
                result = await client.get("/", params={"text": "こんにちは"})
                self.assertEqual(result.status_code, 502)
                self.assertNotIn("secret", result.text)
                self.assertNotIn("test-credential", result.text)

    async def test_reject_self_reference(self):
        with self.assertRaisesRegex(ValueError, "自身"):
            async with self.client(None, LLM_ENDPOINT="http://localhost:1500/v1/chat/completions"):
                self.fail("self-reference accepted")
