import json
from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile

from support import Isolated, put, unity

from Mtool import projects
from Mtool.glossary import Glossary
from Mtool.local_profile import LocalProfile
from desktop import translation_cache
from studio.connection import Connection
from studio.documents import CACHE_FORMAT, FORMAT, Document, json_bytes, load_json
from studio.quality import align, audit, candidates
from studio.workspace import Workspace, scan_folder


class TextWorkflow(Isolated):
    def test_native_and_mtool_keep_separate_drafts(self):
        card = scan_folder(self.example)[1]
        session = Workspace.open(card)
        self.assertIn("native", session.sources)
        self.assertIn("ManualTransFile.json", session.sources)
        session.set_terms({"ミカ": ["美嘉", "人名", "lock"]})
        session.document.set("ミカ", "美嘉", True)
        session.save()
        with ZipFile(BytesIO(session.folder.overlay(session.document.validated()))) as patch:
            self.assertIn("data/Map001.json", patch.namelist())
            self.assertIn("美嘉", patch.read("data/Map001.json").decode())
        second = Workspace.open(card, slot="ManualTransFile.json")
        self.assertEqual(second.document.stats()["done"], 2)
        second.document.set("見つけた？", "找到了吗？")
        second.save()
        self.assertEqual(Workspace.open(card).slot, second.slot)
        original = Workspace.open(card, slot="native")
        self.assertEqual(original.document.data["ミカ"], "美嘉")
        self.assertIn("ミカ", original.document.checked)
        self.assertEqual(original.terms["ミカ"][2], "lock")
        self.assertEqual(Workspace.open(card).slot, "native")

    def test_two_windows_and_source_versions(self):
        source = self.home / "project"
        path = put(source, "ManualTransFile.json", json_bytes({"翻訳": "", "商人": ""}))
        card = scan_folder(source)[1]
        first = Workspace.open(card)
        other = Workspace.open(card)
        first.document.set("翻訳", "翻译")
        first.save()
        other.document.set("翻訳", "译文")
        with self.assertRaises(projects.Conflict):
            other.save()
        path.write_bytes(json_bytes({"翻訳": "", "新しい": ""}))
        updated = Workspace.open(card)
        self.assertTrue(updated.document.has_previous)
        self.assertEqual(updated.document.data["翻訳"], "")
        self.assertEqual(updated.document.proposal(updated.document.previous()), {"翻訳": "翻译"})

    def test_progress_compatibility_and_review_flags(self):
        old = {
            "format": FORMAT,
            "rows": [["ミカ", "ミカ", True], ["見つけた？", "", False]],
            "boundaries": ["ミカ"],
            "speakers": {"見つけた？": "ミカ"},
            "source_id": "a" * 64,
        }
        path = put(self.home, "example.progress.json", json_bytes(old))
        ws = Workspace.file(path)
        self.assertEqual(ws.document.checked, {"ミカ"})
        ws.set_terms({"見つけた": "找到了"})
        ws.document.set("見つけた？", "找到了吗？", True)
        doc = Workspace.file(put(self.home, "second.json", ws.document.progress())).document
        self.assertEqual(doc.data, ws.document.data)
        self.assertEqual(doc.checked, {"ミカ", "見つけた？"})
        self.assertEqual(doc.source_id, old["source_id"])
        self.assertEqual(doc.speakers, old["speakers"])
        self.assertEqual(doc.options["terms"], ws.terms)
        self.assertEqual(projects.catalog(), [])

    def test_incomplete_and_malformed_progress_are_refused(self):
        for body in (
            {"format": FORMAT, "rows": [["a", "b", True]]},
            {"format": FORMAT, "rows": [["a", None, False], ["a", None, False]]},
            {"format": FORMAT, "rows": [["a", "", False]], "speakers": {"c": "x"}},
            {"format": FORMAT, "rows": [["a", "", False]], "studio": {"reviewed": ["a"]}},
            {"format": CACHE_FORMAT, "rows": [["a", "", None, False]]},
            {"format": CACHE_FORMAT, "rows": [["a", "x", "y", False]] * 2},
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                load_json(put(self.home, "bad.json", json_bytes(body)))

    def test_cache_progress_preserves_unmodified_confirmed_line(self):
        initial = "商人=商人\n価格=价格\n"
        origin = put(self.home, "cache.txt", initial.encode())
        ws = Workspace.file(origin)
        ws.set_terms({"価格": "价格"})
        ws.document.set("商人", "商人", True)
        opened = Workspace.file(put(self.home, "resume.json", ws.document.progress()))
        self.assertTrue(opened.unity)
        self.assertEqual(opened.document.checked, {"商人"})
        self.assertEqual(opened.terms, {"価格": "价格"})
        self.assertEqual(opened.document.counts["modified"], 0)
        with self.assertRaises(ValueError):
            opened.document.patch()
        opened.document.set("価格", "售价")
        self.assertEqual(opened.document.patch().decode(), "価格=售价\r\n")
        self.assertEqual(origin.read_bytes(), initial.encode())

    def test_review_cursor_is_source_bound_and_does_not_move_revision(self):
        root = unity(self.home / "cursor")
        card = scan_folder(root)[1]
        ws = Workspace.open(card, bundle=self.bundle)
        doc = ws.document
        rev = doc.rev
        doc.remember(doc.keys[1])
        opened = Workspace.open(card, bundle=self.bundle)
        self.assertEqual(opened.document.rev, rev)
        self.assertEqual(opened.document.resume(), doc.keys[1])
        file = translation_cache.game_file(ws.game, "cache")
        file.write_bytes("こんにちは=你好\n商人=商人\n".encode())
        changed = Workspace.open(card, bundle=self.bundle)
        self.assertEqual(changed.document.resume(), "こんにちは")

    def test_cache_mismatch_cannot_reapply_stale_edits(self):
        root = unity(self.home / "game")
        card = scan_folder(root)[1]
        ws = Workspace.open(card, bundle=self.bundle)
        ws.document.set("こんにちは", "早上好", True)
        ws.save()
        file = translation_cache.game_file(ws.game, "cache")
        file.write_bytes("こんにちは=下午好\n".encode())
        updated = Workspace.open(card, bundle=self.bundle)
        self.assertEqual(updated.document.data["こんにちは"], "下午好")
        self.assertEqual(updated.document.old_cache_keys, {"こんにちは"})
        self.assertFalse(updated.document.checked)

    def test_unsafe_target_never_reaches_patch(self):
        s = r"\C[2]星の鍵\C[0]は20個以上"
        d = Document({"data": {s: ""}})
        d.set(s, "星之钥至少需要20把")
        with self.assertRaises(ValueError):
            d.validated()
        d.set(s, r"\C[2]星之钥\C[0]超过20把")
        with self.assertRaises(ValueError):
            d.validated()
        d.set(s, r"\C[2]星之钥\C[0]至少需要20把")
        self.assertEqual(d.validated(), d.data)
        self.assertEqual(d.counts["errors"], 0)

    def test_audit_ignores_code_numbers_checks_locked_location_and_english_alias(self):
        terms = Glossary.from_dict({"ミカ": ["美嘉", "", "lock"]})
        self.assertFalse(audit("ミカ「1,200円以上」", "美嘉「至少1200元」", terms)[0])
        self.assertTrue(audit("ミカ「こんにちは」", "美香「你好」", terms)[0])
        self.assertTrue(audit(r"ミカ\V[2]です", r"\V[2]美嘉", terms)[0])
        self.assertTrue(audit("商人（Alice）", "商人（爱丽丝）", terms)[0])
        self.assertTrue(audit("日本語", "日语", terms)[0])
        self.assertEqual(align("a\r\nb\rc", "甲\n乙\n丙"), "甲\r\n乙\r丙")
        self.assertEqual(candidates(["ミカさん", "ミカです"], {}, {}), [("ミカ", 2)])

    def test_name_position_protected_while_numbers_moving_lines_are_reviewed(self):
        from studio.quality import name_examples, speaker_plan

        terms = {"ミカ": ["美嘉", "", "lock"]}
        data = {
            "ミカ「明日」": "米卡「明天」",
            "ﾐｶ「今」": "美嘉「现在」",
            "ミカ「ミカ」": "米卡「美嘉」",
            "【ミカ】こんばんは": "【米卡】晚上好",
            "「ミカ」": "「米卡」",
            "ミカ「20個以上」": "米卡「大于20个」",
            "ミカ「済み」": "米卡「确认」",
            r"\C[4]ミカ\C[0]「猫」": r"\C[4]米卡\C[0]「猫」",
        }
        doc = Document({"data": data, "identical": ["ミカ「済み」"]}, options={"terms": terms})
        self.assertEqual(
            speaker_plan(doc),
            {
                "ミカ「明日」": "美嘉「明天」",
                "ミカ「ミカ」": "美嘉「美嘉」",
                "【ミカ】こんばんは": "【美嘉】晚上好",
                r"\C[4]ミカ\C[0]「猫」": r"\C[4]美嘉\C[0]「猫」",
            },
        )
        self.assertIn(("美嘉", 1), name_examples(data, [("ミカ", 7)])["ミカ"])
        self.assertTrue(audit("ミカ「待って」", "路人「美嘉等一下」", doc.glossary)[0])
        self.assertIn("数字条件、比例或正负号有变化", audit("甲20\n乙30", "甲30\n乙20", doc.glossary)[0])
        self.assertIn("请核对数字或百分比", audit("甲20\n乙", "甲\n乙20", doc.glossary)[1])

    def test_keep_source_and_skip_nontext(self):
        d = Document({"data": {"商人": "商人", "img/pictures/商人.png": "", "設定": None}})
        self.assertEqual(d.stats()["total"], 2)
        self.assertEqual(d.counts["pending"], 2)
        d.set("商人", "商人", True)
        self.assertEqual(d.counts["pending"], 1)
        d.set("設定", None, error="超时")
        self.assertIn("設定", d.failures)
        d.set("設定", "设置")
        self.assertEqual(d.counts["done"], 2)
        self.assertFalse(d.failures)


class ModelAndInstallation(Isolated):
    def setUp(self):
        super().setUp()
        self.connection = Connection(
            model="sakura-demo", endpoint="http://localhost:8080/v1", key="session-secret"
        )

    def test_profile_excludes_secrets(self):
        conn = self.connection
        self.assertEqual(conn.route, "http://localhost:8080/v1/chat/completions")
        self.assertEqual(replace(conn, protocol="responses").route, "http://localhost:8080/v1/responses")
        self.assertNotIn(conn.key, repr(conn))
        self.assertNotIn(conn.key, json.dumps(conn.plugin()))
        LocalProfile(action="save", profile=conn.preset()).run()
        self.assertEqual(Connection.local().key, "")
        self.assertEqual(Connection.local().model, conn.model)
        for url in ("http://user:pass@host/v1", "https://host/v1?key=unsafe", "file:///dev"):
            with self.assertRaises(ValueError):
                replace(conn, endpoint=url).validate()

    def test_preview_does_not_write_and_apply_is_bound_to_model(self):
        for il in (True, False):
            root = unity(self.home / str(il), il=il)
            card = scan_folder(root)[1]
            ws = Workspace.open(card, bundle=self.bundle)
            game = ws.game
            before = game.ini()
            self.assertEqual(len(ws.preview(self.connection)), 2)
            self.assertEqual(game.ini(), before)
            self.assertFalse(game.path(game.plugin).is_file())
            with self.assertRaises(ValueError):
                ws.install(replace(self.connection, model="different"))
            _, saved = ws.install(self.connection)
            self.assertTrue(saved)
            self.assertIn(b"Preserve=this", game.ini())
            self.assertNotIn(self.connection.key.encode(), game.ini())
            self.assertTrue(game.path(game.plugin).is_file())
            reopened = Workspace.open(card, bundle=self.bundle)
            self.assertIsNotNone(reopened.undo)
            reopened.rollback()
            self.assertEqual(game.ini(), before)
            self.assertFalse(game.path(game.plugin).is_file())

    def test_strategy_and_cache_are_independent(self):
        ws = Workspace.open(scan_folder(unity(self.home / "Mono"))[1], bundle=self.bundle)
        ws.set_terms({"ミカ": ["美嘉", "", "lock"]})
        ws.set_options({**ws.policy, "ComponentMode": "text", "ImageButtonLabels": {"Play|Off": "暂无存档"}})
        ws.save()
        ws.preview(self.connection)
        ws.set_terms({"商人": "店主"})
        self.assertIsNone(ws.plan)
        saved = projects.strategy(ws.card["id"])["options"]
        self.assertEqual(saved["ComponentMode"], "text")
        self.assertNotIn("Endpoint", saved)
        self.assertIn("ミカ", saved["Dict"])
        self.assertEqual(ws.document.counts["errors"], 1)

    def test_preview_refuses_changed_game(self):
        ws = Workspace.open(scan_folder(unity(self.home / "Mono"))[1], bundle=self.bundle)
        ws.preview(self.connection)
        path = ws.game.path(ws.game.config)
        changed = path.read_bytes() + b"\r\nExternalEdit=True\r\n"
        path.write_bytes(changed)
        with self.assertRaises(ValueError):
            ws.install(self.connection)
        self.assertEqual(path.read_bytes(), changed)
        self.assertFalse(ws.game.path(ws.game.plugin).exists())
