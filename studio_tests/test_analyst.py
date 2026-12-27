"""Offline checks for the analysis model dialog. No project or network access."""

import json
import sys
import time
from dataclasses import replace
from threading import Event, get_ident
from unittest.mock import patch

import httpx
from PySide6.QtCore import QEvent, Qt, QThreadPool, QTimer
from PySide6.QtWidgets import QApplication, QLineEdit
from support import Isolated

from studio.analyst import Analyst, _Dialog, _probe, _Settings
from studio.connection import Connection
from studio.widgets import style


class AnalysisSettings(Isolated):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        style(cls.app)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        super().setUp()
        self.errors = []
        self.enterContext(patch.object(sys, "excepthook", lambda k, v, tb: self.errors.append(v)))
        self.base = Connection(
            endpoint="https://translation.invalid/PRIVATE-ROUTE",
            model="translation-only",
            key="TRANSLATION-SECRET",
            profile="galtransl:4",
        )
        self.path = self.home / "SakuraRPGTools/analyst-profile.json"
        self.analyst = Analyst()
        self.addCleanup(self.finish)

    def finish(self):
        self.assertTrue(QThreadPool.globalInstance().waitForDone(3000))
        self.app.processEvents()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.errors, [])

    def edit(self, callback, base=None):
        def interact():
            dialog = self.app.activeModalWidget()
            try:
                self.assertIsInstance(dialog, _Dialog)
                callback(dialog)
            finally:
                if dialog and dialog.isVisible():
                    dialog.reject()

        QTimer.singleShot(0, interact)
        accepted = self.analyst.edit(base or self.base)
        if self.errors:
            raise self.errors.pop()
        return accepted

    def dialog(self, custom=True):
        dialog = _Dialog(None, self.base, _Settings())
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.show()
        if custom:
            dialog.source.buttons["custom"].click()
        self.app.processEvents()
        return dialog

    def wait(self, condition):
        end = time.monotonic() + 3
        while time.monotonic() < end:
            self.app.processEvents()
            if condition():
                return
            time.sleep(0.005)
        self.fail(f"Timed out, Qt errors: {self.errors}")

    def test_follow_is_live_and_never_copies_translation_details_to_disk(self):
        self.assertTrue(self.analyst.follow)
        self.assertEqual(self.analyst.structured, "auto")
        self.assertEqual(self.analyst.reasoning, "default")
        self.assertIs(self.analyst.connection(self.base), self.base)
        self.assertIn("未填写", self.analyst.description(Connection()))
        self.assertNotIn("SECRET", self.analyst.description(self.base))
        self.assertFalse(self.path.exists())

        def choose(dialog):
            self.assertFalse(dialog.custom.isVisible())
            dialog.mode.setCurrentIndex(dialog.mode.findData("off"))
            dialog.reasoning.setCurrentIndex(dialog.reasoning.findData("none"))
            dialog.save.click()

        self.assertTrue(self.edit(choose, Connection()))
        saved = json.loads(self.path.read_bytes())
        self.assertEqual(saved, {"version": 1, "structured": "off", "reasoning": "none", "connection": None})
        restored = Analyst()
        self.assertEqual(restored.structured, "off")
        self.assertEqual(restored.reasoning, "none")
        self.assertIs(restored.connection(self.base), self.base)
        del saved["reasoning"]
        self.path.write_text(json.dumps(saved), encoding="utf-8")
        self.assertEqual(Analyst().reasoning, "default")
        self.assertEqual(Analyst().structured, "off")

    def test_cancel_and_one_window_use_never_persist(self):
        def enter(dialog):
            dialog.source.buttons["custom"].click()
            self.assertEqual(dialog.key.echoMode(), QLineEdit.Password)
            self.assertFalse(dialog.key.text())
            self.assertFalse(dialog.model.currentText())
            dialog.key.setText("FIRST-SECRET")
            dialog.host.setText("https://analysis.invalid/session/PRIVATE-PATH")
            self.assertFalse(dialog.key.text())
            dialog.key.setText("SECOND-SECRET")
            dialog.model.setEditText("general")
            dialog.mode.setCurrentIndex(dialog.mode.findData("on"))
            dialog.save.click()
            self.assertTrue(dialog.isVisible())
            self.assertIn("仅本次使用", dialog.result.text())
            self.assertNotIn("PRIVATE-PATH", dialog.result.text())
            dialog.apply.click()

        self.assertTrue(self.edit(enter))
        self.assertFalse(self.analyst.follow)
        conn = self.analyst.connection(self.base)
        self.assertEqual((conn.model, conn.key), ("general", "SECOND-SECRET"))
        self.assertNotIn("SECRET", repr(conn))
        self.assertEqual(self.analyst.structured, "on")
        self.assertNotIn("PRIVATE-PATH", self.analyst.description(self.base))

        def cancel(dialog):
            self.assertEqual(dialog.key.text(), "SECOND-SECRET")
            dialog.source.buttons["follow"].click()
            dialog.cancel.click()

        self.assertFalse(self.edit(cancel))
        self.assertIs(self.analyst.connection(Connection()), conn)
        self.assertFalse(self.path.exists())
        self.assertTrue(Analyst().follow)

    def test_separate_profile_roundtrip_and_no_key_or_old_preset_changes(self):
        old = self.path.with_name("model-profile.json")
        old.parent.mkdir(parents=True)
        old.write_bytes(b"translation profile")

        def save(dialog):
            dialog.source.buttons["custom"].click()
            dialog.host.setText("https://analysis.invalid/v1/chat/completions")
            dialog.key.setText("ANALYSIS-SECRET")
            dialog.model.setEditText("general")
            dialog.temperature.setValue(0)
            dialog.top_p.setValue(0.72)
            dialog.timeout.setValue(83)
            dialog.tokens.setValue(9000)
            dialog.protocol.setCurrentIndex(dialog.protocol.findData("responses"))
            self.assertTrue(dialog.host.text().endswith("/v1/responses"))
            self.assertFalse(dialog.temperature.isEnabled())
            self.assertFalse(dialog.top_p.isEnabled())
            dialog.mode.setCurrentIndex(dialog.mode.findData("on"))
            dialog.reasoning.setCurrentIndex(dialog.reasoning.findData("medium"))
            dialog.save.click()

        self.assertTrue(self.edit(save))
        self.assertEqual(self.analyst.connection(self.base).key, "ANALYSIS-SECRET")
        contents = self.path.read_text(encoding="utf-8")
        for secret in ("SECRET", "translation", "PRIVATE-ROUTE", "key", "profile"):
            self.assertNotIn(secret, contents)
        self.assertEqual(old.read_bytes(), b"translation profile")
        restored = Analyst()
        self.assertFalse(restored.follow)
        self.assertEqual(restored.structured, "on")
        self.assertEqual(restored.reasoning, "medium")
        self.assertEqual(
            restored.connection(Connection()),
            Connection(
                endpoint="https://analysis.invalid/v1/responses",
                protocol="responses",
                model="general",
                temperature=0,
                top_p=0.72,
                timeout=83,
                limit=9000,
            ),
        )

        def follow(dialog):
            dialog.source.buttons["follow"].click()
            dialog.apply.click()

        self.assertTrue(self.edit(follow))
        self.assertTrue(self.analyst.follow)
        self.assertEqual(self.path.read_text(encoding="utf-8"), contents)

    def test_reuse_address_is_explicit_and_never_copies_key_model_or_sampling(self):
        base = Connection(
            endpoint="https://example.invalid/v1",
            model="translation-only",
            protocol="responses",
            temperature=1.4,
            top_p=0.98,
            key="TRANSLATION-SECRET",
            timeout=33,
        )

        def configure(dialog):
            self.assertFalse(dialog.reuse.isVisible())
            dialog.source.buttons["custom"].click()
            self.assertTrue(dialog.reuse.isVisible())
            self.assertNotEqual(dialog.host.text(), base.endpoint)
            self.assertEqual(dialog.protocol.currentData(), "chat_completions")
            self.assertEqual((dialog.temperature.value(), dialog.top_p.value()), (0.1, 0.3))
            self.assertEqual(dialog.timeout.value(), 120)
            dialog.timeout.setValue(23)
            dialog.model.setEditText("gemma-local")
            dialog.key.setText("PREVIOUS-SECRET")
            dialog.reasoning.setCurrentIndex(dialog.reasoning.findData("none"))
            dialog.reuse.click()
            self.assertEqual(dialog.host.text(), base.endpoint)
            self.assertEqual(dialog.protocol.currentData(), "responses")
            self.assertFalse(dialog.top_p.isEnabled())
            self.assertFalse(dialog.temperature.isEnabled())
            self.assertEqual(dialog.key.text(), "")
            self.assertEqual(dialog.model.currentText(), "gemma-local")
            self.assertFalse(self.path.exists())
            dialog.save.click()

        self.assertTrue(self.edit(configure, base))
        saved = Analyst()
        conn = saved.connection(base)
        self.assertEqual((conn.model, conn.key, saved.reasoning), ("gemma-local", "", "none"))
        self.assertEqual((conn.temperature, conn.top_p, conn.timeout), (0.1, 0.3, 23))
        self.assertEqual(conn.route, base.route)
        self.assertNotIn("SECRET", self.path.read_text(encoding="utf-8"))

    def test_reuse_refuses_custom_gateway_without_exposing_path_or_losing_edits(self):
        dialog = self.dialog()
        dialog.host.setText("https://analysis.invalid/v1")
        dialog.model.setEditText("general")
        dialog.key.setText("CURRENT-SECRET")
        dialog.reuse.click()
        self.assertEqual(dialog.host.text(), "https://analysis.invalid/v1")
        self.assertEqual(dialog.model.currentText(), "general")
        self.assertEqual(dialog.key.text(), "CURRENT-SECRET")
        self.assertEqual(dialog.result.objectName(), "danger")
        self.assertNotIn("PRIVATE-ROUTE", dialog.result.text())
        self.assertNotIn("SECRET", dialog.result.text())
        self.assertFalse(self.path.exists())

    def test_old_independent_profiles_keep_top_p_omitted(self):
        _Settings(Connection(model="previous", timeout=45)).save()
        old = json.loads(self.path.read_bytes())
        del old["connection"]["top_p"]
        del old["reasoning"]
        self.path.write_text(json.dumps(old), encoding="utf-8")
        self.analyst = Analyst()
        self.assertFalse(self.analyst.follow)
        self.assertIsNone(self.analyst.connection(self.base).top_p)

        def keep_defaults(dialog):
            self.assertEqual(dialog.timeout.value(), 45)
            self.assertEqual(dialog.top_p.value(), dialog.top_p.minimum())
            self.assertEqual(dialog.top_p.text(), "服务默认")
            dialog.save.click()

        self.assertTrue(self.edit(keep_defaults))
        self.assertIsNone(json.loads(self.path.read_bytes())["connection"]["top_p"])
        self.assertIsNone(Analyst().connection(self.base).top_p)

    def test_corrupt_profiles_and_unexpected_fields_are_ignored(self):
        _Settings(Connection(model="example", top_p=None)).save()
        valid = json.loads(self.path.read_bytes())
        self.path.write_text(json.dumps({**valid, "reasoning": "invalid"}), encoding="utf-8")
        self.assertTrue(Analyst().follow)
        for changes in (
            {"key": "SECRET"},
            {"temperature": True},
            {"top_p": True},
            {"top_p": -0.05},
            {"top_p": 1.01},
            {"top_p": "0.3"},
            {"endpoint": "https://example.invalid/SECRET"},
            {"timeout": 600},
            {"limit": -1},
            {"model": []},
        ):
            bad = {**valid, "connection": {**valid["connection"], **changes}}
            self.path.write_text(json.dumps(bad), encoding="utf-8")
            self.assertTrue(Analyst().follow)
        self.path.write_bytes(b"{invalid")
        self.assertTrue(Analyst().follow)
        self.assertEqual(self.path.read_bytes(), b"{invalid")

    def test_invalid_input_and_write_errors_do_not_apply_settings(self):
        dialog = self.dialog()
        dialog.save.click()
        self.assertIn("分析模型 ID", dialog.result.text())
        dialog.model.setEditText("general")
        for url in ("https://user:SECRET@example.invalid", "https://example.invalid/v1?key=SECRET"):
            dialog.host.setText(url)
            dialog.apply.click()
            self.assertEqual(dialog.result.objectName(), "danger")
            self.assertNotIn("SECRET", dialog.result.text())
            self.assertTrue(dialog.isVisible())
        dialog.host.setText("http://localhost:8080/v1")
        with patch("studio.analyst.atomic_write", side_effect=OSError("SECRET")):
            dialog.save.click()
        self.assertNotIn("SECRET", dialog.result.text())
        self.assertTrue(dialog.isVisible())
        self.assertFalse(self.path.exists())

    def test_key_in_model_is_rejected_before_preset_plugin_or_probe(self):
        with (
            patch("studio.analyst.atomic_write") as write,
            patch("studio.connection.Probe") as probe,
            patch.object(httpx.AsyncHTTPTransport, "handle_async_request") as transport,
        ):
            for key, model in (("short", " short "), ("12345678", "model-12345678-suffix")):
                conn = Connection(model=model, key=key)
                settings = _Settings(conn)
                for action in (conn.preset, conn.plugin, conn.probe, settings.save):
                    with self.assertRaises(ValueError) as failure:
                        action()
                    self.assertNotIn(key, str(failure.exception))
                with self.assertRaises(ValueError) as failure:
                    _probe(conn, settings, False, lambda: False)
                self.assertNotIn(key, str(failure.exception))
        write.assert_not_called()
        probe.assert_not_called()
        transport.assert_not_awaited()
        self.assertFalse(self.path.exists())
        self.assertEqual(Connection(model="short-model", key="short").preset()["model"], "short-model")

    def test_independent_model_checks_analysis_and_translation_keys_before_using_settings(self):
        dialog = self.dialog()
        dialog.host.setText("https://analysis.invalid/v1")
        dialog.key.setText("ANALYSIS-SECRET")
        with patch("studio.analyst._probe") as probe, patch("studio.analyst.atomic_write") as write:
            for key in (self.base.key, dialog.key.text()):
                for candidate in (key, "model-" + key + "-suffix"):
                    dialog.model.setEditText(candidate)
                    for action in (dialog.test, dialog.fetch, dialog.save, dialog.apply):
                        action.click()
                        self.assertIsNone(dialog.pending)
                        self.assertTrue(dialog.isVisible())
                        self.assertIn("密钥", dialog.result.text())
                        self.assertNotIn("SECRET", dialog.result.text())
            dialog.key.clear()
            dialog.model.setEditText("model-" + self.base.key)
            dialog.save.click()
            self.assertIn("密钥", dialog.result.text())
        write.assert_not_called()
        probe.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_listing_filters_echoed_keys_and_preserves_keyless_listing_and_switching(self):
        dialog = self.dialog()
        dialog.key.setText("ANALYSIS-SECRET")
        names = ["echo-" + self.base.key, "echo-ANALYSIS-SECRET", "ordinary"]
        with patch("studio.connection.Probe") as probe:
            probe.return_value.run.return_value = {"models": names.copy()}
            dialog.fetch.click()
            self.wait(lambda: dialog.pending is None)
            self.assertEqual(probe.call_args.kwargs["key"], "ANALYSIS-SECRET")
            self.assertNotIn(self.base.key, repr(probe.call_args))
            self.assertEqual(dialog.model.count(), 1)
            self.assertEqual(dialog.model.currentText(), "ordinary")
            probe.return_value.run.return_value = {"models": names.copy()}
            self.assertEqual(self.base.probe(listing=True)["models"], names[1:])
            probe.return_value.run.return_value = {"models": [self.base.key]}
            with self.assertRaises(ValueError):
                self.base.probe(listing=True)
            probe.return_value.run.return_value = {"models": ["local-model"]}
            dialog.key.clear()
            dialog.model.setEditText("")
            dialog.fetch.click()
            self.wait(lambda: dialog.pending is None)
            self.assertEqual(probe.call_args.kwargs["key"], "")
            self.assertEqual(dialog.model.currentText(), "local-model")
            dialog.source.buttons["follow"].click()
            self.assertIsNone(dialog._settings().custom)
            dialog.source.buttons["custom"].click()
            self.assertEqual(dialog._settings().custom.model, "local-model")
        self.assertFalse(self.path.exists())

    def test_later_translation_key_cannot_expose_a_matching_saved_model_name(self):
        custom = Connection(endpoint="https://independent.invalid/v1", model="local-" + self.base.key)
        self.analyst._settings = _Settings(custom)
        self.assertIs(self.analyst.connection(Connection()), custom)
        safe = self.analyst.connection(self.base)
        self.assertEqual(safe.endpoint, custom.endpoint)
        self.assertNotIn(self.base.key, self.analyst.description(self.base))
        self.assertNotIn(self.base.key, safe.model)
        with self.assertRaises(ValueError):
            safe.validate()
        # Removing the temporary key does not change a valid independent selection.
        self.assertIs(self.analyst.connection(replace(self.base, key="")), custom)

    def test_short_screen_keeps_controls_reachable(self):
        dialog = self.dialog()
        dialog.resize(480, 352)
        self.app.processEvents()
        self.assertGreater(dialog.area.verticalScrollBar().maximum(), 0)
        self.assertEqual(dialog.area.horizontalScrollBar().maximum(), 0)
        for control in (dialog.cancel, dialog.apply, dialog.save, dialog.test):
            self.assertTrue(control.isVisible())
            self.assertTrue(dialog.rect().contains(control.geometry()))

    def test_model_list_off_thread_filters_malformed_ids_and_stale_results(self):
        dialog = self.dialog()
        dialog.key.setText("SECRET")
        thread = get_ident()
        calls = []

        def list_models(conn, *, listing):
            calls.append((get_ident(), conn, listing))
            return {"models": ["", None, "x" * 513, "a\nb", "SECRET", "general"]}

        with patch.object(Connection, "probe", list_models):
            dialog.fetch.click()
            self.wait(lambda: dialog.pending is None)
        self.assertEqual(len(calls), 1)
        self.assertNotEqual(calls[0][0], thread)
        self.assertEqual(calls[0][1].key, "SECRET")
        self.assertTrue(calls[0][2])
        self.assertEqual(dialog.model.count(), 1)
        self.assertEqual(dialog.model.currentText(), "general")
        dialog.host.setText("https://other.invalid/v1")
        self.assertEqual(dialog.model.count(), 0)
        self.assertEqual(dialog.key.text(), "")
        self.assertFalse(self.path.exists())

    def test_probe_uses_only_fixed_greeting_and_validates_typed_json(self):
        dialog = self.dialog(custom=False)
        dialog.mode.setCurrentIndex(dialog.mode.findData("on"))
        dialog.reasoning.setCurrentIndex(dialog.reasoning.findData("high"))
        with patch("studio.harness.provider.Provider") as factory:
            provider = factory.return_value
            provider.format_mode = "json_schema"
            provider.return_value = {"greeting": True}
            dialog.test.click()
            self.wait(lambda: dialog.pending is None)
            self.assertEqual(dialog.result.objectName(), "good")
            self.assertIn("JSON Schema", dialog.result.text())
            self.assertIs(factory.call_args.args[0], self.base)
            self.assertEqual(factory.call_args.kwargs["structured"], "on")
            self.assertEqual(factory.call_args.kwargs["reasoning"], "high")
            task, prompt, payload = provider.call_args.args
            self.assertEqual(task, "probe")
            self.assertEqual(payload, {"text": "こんにちは"})
            self.assertNotIn("PRIVATE-ROUTE", prompt)
            self.assertNotIn("SECRET", prompt)
            for result in ({}, {"greeting": 1}, {"greeting": "true"}, {"greeting": True, "extra": 1}):
                provider.return_value = result
                with self.assertRaisesRegex(ValueError, "问候语"):
                    _probe(self.base, _Settings(), False, lambda: False)
            provider.side_effect = ValueError("PRIVATE-ROUTE SECRET")
            dialog.test.click()
            self.wait(lambda: dialog.pending is None)
        self.assertEqual(dialog.result.objectName(), "danger")
        self.assertNotIn("SECRET", dialog.result.text())
        self.assertFalse(self.path.exists())

    def test_real_provider_with_offline_transport_uses_only_the_analysis_connection(self):
        requests = []

        async def handler(_transport, request):
            requests.append(request)
            answer = '{"greeting":true}'
            if request.url.path.endswith("responses"):
                reply = {
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": answer}],
                        }
                    ],
                }
            else:
                reply = {"choices": [{"message": {"content": answer}}]}
            return httpx.Response(200, stream=httpx.ByteStream(json.dumps(reply).encode()))

        dialog = self.dialog()
        dialog.host.setText("https://analysis.invalid/v1")
        dialog.key.setText("ANALYSIS-SECRET")
        dialog.model.setEditText("general")
        with patch.object(httpx.AsyncHTTPTransport, "handle_async_request", handler):
            for index, field in enumerate(("messages", "input")):
                dialog.protocol.setCurrentIndex(index)
                dialog.test.click()
                self.wait(lambda: dialog.pending is None)
                self.assertEqual(dialog.result.objectName(), "good", dialog.result.text())
                self.assertEqual(len(requests), index + 1)
                req = requests[-1]
                self.assertEqual(req.url.host, "analysis.invalid")
                self.assertEqual(req.headers["authorization"], "Bearer ANALYSIS-SECRET")
                self.assertNotIn(b"SECRET", req.content)
                self.assertNotIn(b"translation-only", req.content)
                body = json.loads(req.content)
                self.assertEqual(body["model"], "general")
                self.assertNotIn("reasoning", body)
                self.assertNotIn("reasoning_effort", body)
                system, user = body[field]
                self.assertEqual(system["role"], "system")
                self.assertIn("greeting", system["content"])
                self.assertEqual(user["role"], "user")
                self.assertEqual(json.loads(user["content"]), {"text": "こんにちは"})
                if field == "input":
                    self.assertNotIn("temperature", body)
                    self.assertNotIn("top_p", body)
                    self.assertIs(body["store"], False)
                else:
                    self.assertEqual((body["temperature"], body["top_p"]), (0.1, 0.3))
            dialog.protocol.setCurrentIndex(0)
            self.assertTrue(dialog.top_p.isEnabled())
            for value in (0, 1, None):
                dialog.top_p.setValue(value if value is not None else dialog.top_p.minimum())
                dialog.test.click()
                self.wait(lambda: dialog.pending is None)
                payload = json.loads(requests[-1].content)
                if value is None:
                    self.assertNotIn("top_p", payload)
                else:
                    self.assertEqual(payload["top_p"], value)
        self.assertFalse(self.path.exists())

    def test_reasoning_parameter_rejection_requires_explicit_change(self):
        requests = []

        async def reject(_transport, request):
            requests.append(json.loads(request.content))
            detail = b'{"error":"unsupported reasoning_effort SECRET"}'
            return httpx.Response(400, stream=httpx.ByteStream(detail))

        dialog = self.dialog()
        dialog.host.setText("https://analysis.invalid/v1")
        dialog.model.setEditText("general")
        with patch.object(httpx.AsyncHTTPTransport, "handle_async_request", reject):
            for index, strength in enumerate(("none", "low")):
                dialog.protocol.setCurrentIndex(index)
                dialog.reasoning.setCurrentIndex(dialog.reasoning.findData(strength))
                dialog.test.click()
                self.wait(lambda: dialog.pending is None)
                self.assertEqual(dialog.result.objectName(), "danger")
                self.assertNotIn("SECRET", dialog.result.text())
                self.assertIn("服务默认", dialog.result.text())
                self.assertEqual(dialog.reasoning.currentData(), strength)
                self.assertEqual(len(requests), index + 1)
        self.assertEqual(requests[0]["reasoning_effort"], "none")
        self.assertEqual(requests[1]["reasoning"], {"effort": "low"})

    def test_automatic_schema_negotiation_keeps_reasoning_off_and_checks_boolean(self):
        requests = []

        async def require_schema(_transport, request):
            body = json.loads(request.content)
            requests.append(body)
            if body["response_format"]["type"] == "json_object":
                error = b'{"error":"unsupported json_object, response_format must be json_schema"}'
                return httpx.Response(400, stream=httpx.ByteStream(error))
            reply = {"choices": [{"message": {"content": '{"greeting":true}'}}]}
            return httpx.Response(200, stream=httpx.ByteStream(json.dumps(reply).encode()))

        dialog = self.dialog()
        dialog.model.setEditText("general")
        dialog.reasoning.setCurrentIndex(dialog.reasoning.findData("none"))
        with patch.object(httpx.AsyncHTTPTransport, "handle_async_request", require_schema):
            dialog.test.click()
            self.wait(lambda: dialog.pending is None)
        self.assertEqual(dialog.result.objectName(), "good", dialog.result.text())
        self.assertIn("JSON Schema", dialog.result.text())
        self.assertEqual([body["reasoning_effort"] for body in requests], ["none", "none"])
        schema = requests[1]["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema["properties"], {"greeting": {"type": "boolean"}})
        self.assertFalse(self.path.exists())

    def test_explicit_stop_edit_and_close_discard_late_results(self):
        dialog = self.dialog(custom=False)
        for action in (dialog.test.click, lambda: dialog.mode.setCurrentIndex(1), dialog.reject):
            entered, release, finished = Event(), Event(), Event()

            def slow(*args, entered=entered, release=release, finished=finished):
                entered.set()
                release.wait(2)
                finished.set()
                return "stale result"

            with patch("studio.analyst._probe", side_effect=slow):
                dialog.test.click()
                self.wait(entered.is_set)
                job = dialog.pending
                action()
                self.assertTrue(job.stop.is_set())
                self.assertIsNone(dialog.pending)
                release.set()
                self.wait(finished.is_set)
                self.assertTrue(QThreadPool.globalInstance().waitForDone(2000))
                self.app.processEvents()
                self.assertNotIn("stale", dialog.result.text())
