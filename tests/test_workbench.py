"""Loopback integration tests. No GGUF files, GPU, API credentials or internet needed."""

from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urljoin, urlsplit

from fastapi.testclient import TestClient
import httpx

import workbench


class WorkbenchAssetsTests(unittest.TestCase):
    def test_local_context_requires_no_model_and_removes_scripts(self):
        body = {"context_size": 3, "context_mode": "smart", "context_chars": 80,
                "text": "「次だ」", "rows": [["「朝だ」","「早晨」"], ["#scene 2",None], ["設定","设置"],
                    ["「${f(1)}雨だ」","「${f(1)}下雨了」"], ["「星乃」","「星野」"]]}
        with TestClient(workbench.app, base_url="http://127.0.0.1:1510") as client:
            with patch("workbench.translate_text") as translate:
                result = client.post("/api/context",json=body)
                self.assertEqual(result.json()["history"],[["「 雨だ」","「 下雨了」"],["「星乃」","「星野」"]])
                translate.assert_not_called()
                body["context_mode"] = "unknown"
                self.assertEqual(client.post("/api/context",json=body).status_code,422)

    def test_home_and_local_artwork(self):
        with TestClient(workbench.app, base_url="http://127.0.0.1:1510") as client:
            def read(path, media_type):
                response = client.get(path)
                self.assertEqual(response.status_code, 200, path)
                self.assertEqual(response.headers["content-type"].split(";")[0], media_type, path)
                self.assertTrue(response.content, path)
                return response

            home = read("/", "text/html")
            self.assertIn('href="/style.css"', home.text)
            self.assertIn('src="/app.js"', home.text)
            read("/app.js", "text/javascript")
            read("/game-text.js", "text/javascript")
            read("/term-review.js", "text/javascript")
            read("/term-review.css", "text/css")
            read("/review.js", "text/javascript")
            read("/model-profile.js", "text/javascript")
            read("/projects.js", "text/javascript")
            read("/projects.css", "text/css")
            css = read("/style.css", "text/css")
            images = set(re.findall(r"""url\(\s*['"]?([^'")\s]+)['"]?\s*\)""", css.text))
            images = {urljoin("/style.css", src) for src in images if not src.startswith(("data:", "#"))}
            self.assertTrue(images, "Missing local empty-state artwork")
            types = {".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp"}
            for src in images:
                with self.subTest(image=src):
                    url = urlsplit(src)
                    self.assertFalse(url.scheme or url.netloc, "Artwork must be available offline")
                    suffix = os.path.splitext(url.path)[1].lower()
                    image = read(src, types[suffix])
                    if suffix == ".png":
                        self.assertTrue(image.content.startswith(b"\x89PNG\r\n\x1a\n"))
                    elif suffix == ".svg":
                        self.assertIn(b"<svg", image.content)

            # An existing file in web/ should also be inaccessible without an allowlist entry.
            with patch.dict(workbench.ASSETS):
                del workbench.ASSETS["app.js"]
                self.assertEqual(client.get("/app.js").status_code, 404)
            self.assertEqual(client.get("/README.md").status_code, 404)


class LocalModel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.received.append((self.path, self.headers.get("Authorization")))
        if self.path == "/redirect/models":
            self.send_response(302)
            self.send_header("Location", "/v1/models")
            self.end_headers()
            return
        if self.path != "/v1/models":
            self.send_error(401, "hidden")
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"data":[{"id":"local","path":"hidden"},{"id":"local"},{"id":"galtransl"},{"id":2}]}')

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.received.append((body, self.headers.get("Authorization")))
        if self.path == "/wait":
            self.server.started.set()
            self.server.resume.wait(10)
        if body.get("messages",body.get("input"))[-1]["content"].endswith("だめ"):
            self.send_error(401, "must-not-be-forwarded")
            return
        output = {"choices": [{"message": {"content": "你好"}}]}
        if self.path == "/v1/responses":
            output = {"status":"completed","output":[
                {"type":"reasoning","summary":[]},
                {"type":"message","role":"assistant","status":"completed",
                 "content":[{"type":"output_text","text":"你"},{"type":"output_text","text":"好"}]}
            ]}
        data = json.dumps(output).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class WorkbenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = ThreadingHTTPServer(("127.0.0.1", 0), LocalModel)
        cls.model.started = threading.Event()
        cls.model.resume = threading.Event()
        threading.Thread(target=cls.model.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.model.server_close)
        cls.addClassCleanup(cls.model.shutdown)

    def setUp(self):
        self.model.received = []
        self.model.started.clear()
        self.model.resume.clear()
        self.config = {"endpoint": f"http://127.0.0.1:{self.model.server_port}/chat",
                       "model": "local", "dict": {"こんにちは": ["你好", "问候"]}, "retries": 0}
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {"NO_PROXY": "127.0.0.1", "LLM_API_KEY": "ambient"}))
        stack.enter_context(patch.object(workbench, "current", None))
        stack.enter_context(patch.object(workbench, "bridge", workbench.Bridge(0)))
        self.client = stack.enter_context(TestClient(workbench.app, base_url="http://127.0.0.1:1510"))
        self.addCleanup(self.model.resume.set)

    def test_local_api_and_errors_hide_secrets(self):
        payload = {"config": {**self.config, "api_key": "secret", "timeout": -1}}
        for header in ({"Origin": "http://localhost:6543"}, {"Sec-Fetch-Site": "cross-site"},
                       {"Host": "example.invalid:1510"}):
            response = self.client.post("/api/test", headers=header, json=payload)
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.post("/api/test", content="{}").status_code, 415)
        response = self.client.post("/api/test", json=payload)
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("secret", response.text)
        for endpoint in ("file:///example", "http://127.0.0.1:1500", "http://localhost:1510"):
            response = self.client.post("/api/test", json={"config": {**self.config, "endpoint": endpoint}})
            self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get("/workbench.py").status_code, 404)
        self.assertFalse(self.model.received)

    def test_trial_and_background_job(self):
        self.assertIsNone(self.client.get("/api/jobs/current").json())
        trial = self.client.post("/api/test", json={"config": self.config})
        self.assertEqual(trial.json(), {"translation": "你好"})
        request, auth = self.model.received[0]
        self.assertIsNone(auth)
        self.assertIn("こんにちは->你好 #问候", request["messages"][-1]["content"])
        data = {"こんにちは": "", "世界": "原有翻译", "だめ": None, "img/顔.png": "img/顔.png"}
        response = self.client.post("/api/jobs", json={"config": self.config, "data": data})
        task = "/api/jobs/" + response.json()["id"]
        state = self.wait_for_result(task)
        self.assertEqual(self.client.get("/api/jobs/current").json(), state)
        self.assertEqual((state["status"], state["completed"], state["failures"]), ("done", 4, 1))
        self.assertEqual(state["recent"], [{"source": "こんにちは", "translation": "你好"}])
        self.assertEqual(state["errors"][0]["line"], 3)
        self.assertIn("401", state["errors"][0]["message"])
        self.assertNotIn("must-not-be-forwarded", str(state))
        self.assertEqual(self.client.get(task + "/result").json(), {**data, "こんにちは": "你好"})
        self.assertEqual(len(self.model.received), 3)

    def test_model_list_is_explicit_restricted_and_deduplicated(self):
        root = self.config["endpoint"].removesuffix("/chat")
        for route in ("/v1/responses", "/v1/chat/completions/"):
            response = self.client.post("/api/models",json={"endpoint":root+route, "api_key":"test-value"})
            self.assertEqual(response.json(),{"models":["local","galtransl"]})
            self.assertEqual(self.model.received[-1],("/v1/models","Bearer test-value"))
        for route in ("/wrong/responses","/redirect/chat/completions"):
            response = self.client.post("/api/models",json={"endpoint":root+route})
            self.assertEqual(response.status_code,502)
            self.assertNotIn("hidden",response.text)
        for endpoint in (root+"/custom",root+"/chat/completions?secret=x","http://127.0.0.1:1510/responses"):
            response = self.client.post("/api/models",json={"endpoint":endpoint, "api_key":"hidden"})
            self.assertEqual(response.status_code,422)
            self.assertNotIn("hidden",response.text)
        self.assertEqual(len(self.model.received),4)

    def test_responses_trial_and_translator_bridge(self):
        self.config.update(api_protocol="responses", api_key="test-value",
                           endpoint=urljoin(self.config["endpoint"],"/v1/responses"))
        response = self.client.post("/api/test",json={"config":self.config})
        self.assertEqual(response.json(),{"translation":"你好"})
        bridge = self.client.post("/api/bridge/start",json={"config":self.config})
        self.assertEqual(bridge.status_code,200,bridge.text)
        payload = {"messages":[{"role":"user","content":json.dumps(["こんにちは"])}]}
        with httpx.Client(trust_env=False) as http:
            response = http.post(bridge.json()["url"], json=payload)
        self.assertEqual(json.loads(response.json()["choices"][0]["message"]["content"]),["你好"])
        self.assertEqual(len(self.model.received),2)
        for body,auth in self.model.received:
            self.assertEqual(auth,"Bearer test-value")
            self.assertFalse(body["store"])
            self.assertFalse(body["stream"])
            self.assertNotIn("messages",body)
            self.assertNotIn("frequency_penalty",body)
            self.assertEqual(body["max_output_tokens"],512)
            self.assertEqual(body["model"],"local")
            self.assertIn("こんにちは->你好",body["input"][-1]["content"])

    def test_invalid_export_does_not_replace_current_job(self):
        data = {"こんにちは": "人工校对"}
        response = self.client.post("/api/jobs", json={"data": data, "config": self.config})
        task = "/api/jobs/" + response.json()["id"]
        self.wait_for_result(task)
        for invalid in ([], {}, {"はい": ["译文"]}):
            response = self.client.post("/api/jobs", json={"data": invalid, "config": self.config})
            self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get(task + "/result").json(), data)
        self.assertFalse(self.model.received)

    def wait_for_result(self, task):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            state = self.client.get(task).json()
            if state["status"] not in ("running", "stopping"):
                return state
            time.sleep(0.02)
        self.fail("job did not finish")

    def test_defer_single_lines_once_only_without_changing_checkpoints_or_keys(self):
        full = "朝だ\r\n昼だ"
        data = {full: None, "朝だ": None, "昼だ": "", "森": "森", "人工": "人工译文"}
        payload = {"config": self.config, "data": data, "identical": ["森"], "deferred": ["朝だ", "昼だ"]}
        job = self.client.post("/api/jobs", json=payload).json()
        path = "/api/jobs/" + job["id"]
        state = self.wait_for_result(path)
        self.assertEqual((state["deferred"], state["failures"], len(self.model.received)), (2, 0, 2))
        self.assertEqual((job["total"], state["completed"], state["total"]), (3, 3, 3))
        saved = self.client.get(path + "/checkpoint?with_state=true").json()
        self.assertEqual(saved, {"data": {**data, full: "你好\r\n你好"}, "identical": ["森"]})
        for invalid in [["森"], ["人工"], [full], ["不存在"]]:
            self.assertEqual(self.client.post("/api/jobs", json={**payload, "deferred": invalid}).status_code, 422)
        retry = self.client.post("/api/jobs", json={**saved, "config": self.config}).json()
        state = self.wait_for_result("/api/jobs/" + retry["id"])
        self.assertEqual((state["deferred"], len(self.model.received)), (0, 4))
        self.assertEqual((state["completed"], state["total"]), (5, 5))

    def test_progress_distinguishes_same_translation_from_untranslated_input(self):
        payload = {"config": self.config, "data": {"魔法": "魔法", "你好": "", "森": "森"}, "identical": ["魔法"]}
        task = "/api/jobs/" + self.client.post("/api/jobs", json=payload).json()["id"]
        self.assertEqual(self.wait_for_result(task)["status"], "done")
        self.assertEqual(len(self.model.received), 2)
        state = self.client.get(task + "/result?with_state=true").json()
        self.assertEqual(set(state["identical"]), {"魔法", "你好"})
        self.assertEqual(state["data"], {"魔法": "魔法", "你好": "你好", "森": "你好"})
        self.assertEqual(state["data"], self.client.get(task + "/result").json())
        self.assertEqual(state, self.client.get(task + "/checkpoint?with_state=true").json())
        for bad in (["不存在"], ["你好"]):
            response = self.client.post("/api/jobs", json={**payload,"identical":bad})
            self.assertEqual(response.status_code, 422)
        resumed = self.client.post("/api/jobs", json={**state, "config": self.config})
        self.wait_for_result("/api/jobs/" + resumed.json()["id"])
        self.assertEqual(len(self.model.received), 2)

    def test_stop_preserves_unfinished_rows(self):
        self.config["endpoint"] = self.config["endpoint"].replace("/chat", "/wait")
        payload = {"config": self.config, "data": {"こんにちは": "", "まだ": None}}
        task = "/api/jobs/" + self.client.post("/api/jobs", json=payload).json()["id"]
        self.assertTrue(self.model.started.wait(5))
        self.assertEqual(self.client.post("/api/jobs", json=payload).status_code, 409)
        self.assertEqual(self.client.get(task + "/result").status_code, 409)
        self.assertEqual(self.client.get(task + "/checkpoint").json(), payload["data"])
        self.assertEqual(self.client.post(task + "/stop", json={}).json()["status"], "stopping")
        self.model.resume.set()
        self.assertEqual(self.wait_for_result(task)["status"], "stopped")
        self.assertEqual(len(self.model.received), 1)
        self.assertIsNone(self.client.get(task + "/result").json()["まだ"])
        self.assertEqual(self.client.get(task + "/checkpoint").json(), {"こんにちは":"你好", "まだ":None})

    def test_checkpoint_contains_full_document_and_no_settings(self):
        data = {f"台詞{i}": "" for i in range(20)}
        data.update({"人工": "校对结果", "これは": None})
        job = workbench.Job(data)
        for i in range(15):
            job.result(f"台詞{i}", f"译文{i}")
        workbench.current = job
        path = f"/api/jobs/{job.id}/checkpoint"
        expected = {**data, **{f"台詞{i}": f"译文{i}" for i in range(15)}}
        self.assertEqual(len(job.snapshot()["recent"]), 10)
        self.assertEqual(self.client.get(path).json(), expected)
        self.assertEqual(self.client.get(path.replace(job.id, "stale")).status_code, 404)
        copy = job.checkpoint()
        job.result("これは", "这是")
        self.assertIsNone(copy["これは"])
        self.assertEqual(self.client.get(path).json()["これは"], "这是")

    def test_bridge_preserves_existing_server(self):
        workbench.bridge.port = self.model.server_port
        response = self.client.post("/api/bridge/start", json={"config": self.config})
        self.assertEqual(response.status_code, 409)
        self.assertFalse(self.client.post("/api/bridge/stop", json={}).json()["running"])
        self.assertEqual(self.client.post("/api/test", json={"config": self.config}).status_code, 200)

    def test_real_bridge_lifecycle(self):
        self.config.update(model_type="sakura", model_version="2.0beta1", api_key="test-value")
        self.config["dict"]["未命中"] = "大词典" * 12000
        response = self.client.post("/api/bridge/start", json={"config": self.config})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["running"])
        self.assertNotIn("test-value", response.text)
        payload = {"messages": [{"role": "user", "content": json.dumps(["こんにちは"])}]}
        with httpx.Client(trust_env=False) as http:
            reply = http.post(response.json()["url"], json=payload)
        self.assertEqual(json.loads(reply.json()["choices"][0]["message"]["content"]), ["你好"])
        request, auth = self.model.received[0]
        self.assertEqual(auth, "Bearer test-value")
        self.assertEqual([msg["role"] for msg in request["messages"]], ["user"])
        self.assertIn("こんにちは->你好 #问候", request["messages"][0]["content"])
        self.assertNotIn("大词典", request["messages"][0]["content"])
        self.assertFalse(self.client.post("/api/bridge/stop", json={}).json()["running"])
        self.assertFalse(self.client.get("/api/bridge").json()["running"])
