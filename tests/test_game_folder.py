import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient

import workbench
from Mtool.game_folder import GameFolder
from Mtool.main import build_config, run_data
from Mtool.translator import make_request


def cmd(code, *args):
    return {"code": code, "parameters": list(args)}


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8-sig")


class FolderTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = self.root / "www/data"
        self.map = self.base / "Map001.json"
        write(self.base / "System.json", {"gameTitle": "サンプル"})
        self.line = r"\C[2]薬草\C[0]だよ。"
        self.commands = [
            cmd(101, "顔画像", 0, 0, 2, "美咲"),
            cmd(401, "「ようこそ！」"),
            cmd(401, self.line),
            cmd(102, ["はい", "いいえ"]),
            cmd(402, 0, "はい"),
            cmd(401, "「出発しよう！」"),
            cmd(402, 1, "いいえ"),
            cmd(401, "「またね！」"),
            cmd(355, 'msg("脚本")'),
            cmd(356, "コマンド"),
            cmd(108, "メモ"),
        ]
        write(self.map, {"events": [None, {"name": "イベント名", "pages": [{"list": self.commands}]}]})
        write(self.base / "CommonEvents.json", [None, {"list": [cmd(405, "遠い昔の物語。")]}])
        write(
            self.base / "Actors.json",
            [None, {"name": "美咲", "note": "設定", "characterName": "人物画像"}],
        )
        write(self.root / "save/file1.json", {"name": "セーブ"})

    def test_extract_and_build_overlay_without_writes(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*.json")}
        game = GameFolder(self.root)
        self.assertEqual(game.engine, "RPG Maker MV")
        doc = game.load()
        self.assertEqual(
            list(doc["data"]),
            [
                "美咲",
                "「ようこそ！」",
                self.line,
                "はい",
                "いいえ",
                "「出発しよう！」",
                "「またね！」",
                "遠い昔の物語。",
            ],
        )
        self.assertIn("「またね！」", doc["boundaries"])
        self.assertNotIn(self.line, doc["boundaries"])
        self.assertEqual(doc["occurrences"], 11)
        self.assertRaises(ValueError, game.overlay, {self.line: "是药草。"})
        data = {"はい": "是", self.line: r"是\C[2]药草\C[0]。", "コマンド": "bad", "美咲": "美笑"}
        with ZipFile(io.BytesIO(game.overlay(data))) as z:
            self.assertEqual(set(z.namelist()), {"www/data/Actors.json", "www/data/Map001.json"})
            after = json.loads(z.read("www/data/Map001.json"))
        sequence = after["events"][1]["pages"][0]["list"]
        self.assertEqual(sequence[3]["parameters"][0], ["是", "いいえ"])
        self.assertEqual(sequence[4]["parameters"][1], "是")
        self.assertEqual(sequence[0]["parameters"][0], "顔画像")
        self.assertEqual(sequence[-2], self.commands[-2])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*.json")})
        write(self.map, {"events": []})
        self.assertRaisesRegex(ValueError, "变化", game.overlay, data)

    def test_manual_and_direct_mz(self):
        write(self.root / "js/rmmz_core.js", {})
        write(self.root / "data/System.json", {})
        write(self.root / "data/Troops.json", [{"pages": [{"list": [cmd(401, "戦うよ！")]}]}])
        write(self.root / "MTool/ManualTransFile.json", {"魔法": "魔法"})
        write(self.root / "ManualTransFile.translated.json", {"ねこ": "猫"})
        (self.root / "www").rename(self.root / "archive")
        folder = GameFolder(self.root)
        self.assertEqual(folder.describe()["engine"], "RPG Maker MZ")
        self.assertEqual(folder.load(0)["data"], {"ねこ": "猫"})
        self.assertEqual(folder.load(1)["data"], {"魔法": "魔法"})
        self.assertEqual(folder.load()["data"], {"戦うよ！": ""})
        self.assertRaises(ValueError, folder.load, -1)
        self.assertRaises(ValueError, folder.load, 2)

    def test_folder_ticket_and_cancellation(self):
        with TestClient(workbench.app, base_url="http://127.0.0.1:1510") as client:
            with patch.object(workbench, "choose_game", return_value=None) as picker:
                self.assertEqual(
                    client.post("/api/game/select", json={"path": str(self.root)}).status_code, 422
                )
                picker.assert_not_called()
                self.assertIsNone(client.post("/api/game/select", json={}).json())
            with patch.object(workbench, "choose_game", return_value=self.root):
                selected = client.post("/api/game/select", json={}).json()
            grant = {"ticket": selected["ticket"]}
            self.assertEqual(client.post("/api/game/load", json={"ticket": "stale"}).status_code, 409)
            self.assertTrue(client.post("/api/game/load", json=grant).json()["native"])
            patch_file = client.post("/api/game/export", json={**grant, "data": {"はい": "是"}})
            self.assertEqual(patch_file.headers["content-type"], "application/zip")

    def test_skip_incomplete_source_and_protect_scene_order(self):
        data = {
            "「ずっと待ってた！」": "「一直等着呢！」",
            "「行こう！」": "",
            "「違うよ！」": "",
            "「誰ですか？」": "",
        }
        config = build_config(
            {"context_size": 3, "context_mode": "smart", "batch_size": 8}, use_env=False
        )
        batches = []

        def reply(lines, config, history, *args):
            batches.append((lines, list(history)))
            return ["「完成！」"] * len(lines)

        with patch("Mtool.translator._request", side_effect=reply):
            self.assertEqual(run_data(data, config, boundaries={"「違うよ！」"}), 0)
        self.assertEqual(len(batches), 2)
        self.assertEqual(batches[0][1], [("「ずっと待ってた！」", "「一直等着呢！」")])
        self.assertEqual(batches[1][1], [])

    def test_split_native_batches_even_with_history_off(self):
        data = {"「橋です！」": "", "「別の話！」": "", "「またね！」": ""}
        config = build_config({"context_size": 0, "batch_size": 8}, use_env=False)
        with patch(
            "Mtool.translator._request", side_effect=lambda lines, *args: ["「完成！」"] * len(lines)
        ) as ask:
            self.assertEqual(run_data(data, config, boundaries={"「別の話！」"}), 0)
        self.assertEqual([call.args[0] for call in ask.call_args_list], [list(data)[:1], list(data)[1:]])

    def test_nonstandard_json_and_model_notes_never_go_in_overlay(self):
        write(self.root / "ManualTransFile.progress.json", {"invalid": []})
        game = GameFolder(self.root)
        self.assertEqual(game.manual, [])
        game.load()
        self.assertRaises(ValueError, game.overlay, {"はい": "<think>分析</think>是"})
        self.assertRaises(ValueError, game.overlay, {"はい": "img/face.png"})
        write(self.base / "System.json", {"versionId": 42})
        self.assertRaisesRegex(ValueError, "System", game.overlay, {"はい": "是"})
        write(self.base / "Map005.json", {"events": []})
        self.assertRaisesRegex(ValueError, "清单", game.overlay, {"はい": "是"})
        for text in ['{"events": [], "events": []}', '{"events":[NaN]}']:
            self.map.write_text(text, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Map001"):
                game.load()

    def test_localize_builtin_menu_and_message_labels_only(self):
        system = {
            "gameTitle": "勇者",
            "currencyUnit": "金貨",
            "switches": ["勇者"],
            "title1Name": "勇者",
            "variables": ["所持金"],
            "terms": {
                "basic": ["勇者"],
                "commands": [None, "戦う"],
                "params": ["攻撃力"],
                "messages": {"obtainItem": "%1を手に入れた！"},
                "extension": "未対応",
            },
        }
        write(self.base / "System.json", system)
        game = GameFolder(self.root)
        result = game.load()
        self.assertEqual(
            list(result["data"])[-5:], ["金貨", "勇者", "戦う", "攻撃力", "%1を手に入れた！"]
        )
        self.assertNotIn("未対応", result["data"])
        self.assertRaises(ValueError, game.overlay, {"%1を手に入れた！": "得到了物品！"})
        with ZipFile(
            io.BytesIO(game.overlay({"勇者": "英雄", "戦う": "战斗", "%1を手に入れた！": "获得%1！"}))
        ) as z:
            actual = json.loads(z.read("www/data/System.json"))
        expected = {
            **system,
            "terms": {
                **system["terms"],
                "basic": ["英雄"],
                "commands": [None, "战斗"],
                "messages": {"obtainItem": "获得%1！"},
            },
        }
        self.assertEqual(actual, expected)

    def test_mz_speaker_links_and_resume_metadata(self):
        commands = [
            cmd(101, "Face1", 0, 0, 2, "ミカ"),
            cmd(401, "うん"),
            cmd(401, "共通だ。"),
            cmd(101, "Face2", 0, 0, 2, "レン"),
            cmd(401, "共通だ。"),
            cmd(401, "違うよ"),
            cmd(101, "Face1", 0, 0, 2, "ミカ"),
            cmd(401, "そう"),
        ]
        write(self.map, {"events": [{"pages": [{"list": commands}]}]})
        game = GameFolder(self.root)
        doc = game.load()
        speakers = {"うん": "ミカ", "違うよ": "レン", "そう": "ミカ"}
        self.assertEqual(doc["speakers"], speakers)
        self.assertEqual(len(doc["source_id"]), 64)
        self.assertEqual(doc["source_id"], GameFolder(self.root).load()["source_id"])
        rows = [("うん", "嗯"), ("違うよ", "不对"), ("商人「薬だ。」", "小贩「药品。」")]
        request = workbench.HistoryPreview(
            text="そう",
            rows=rows,
            speakers=speakers,
            context_size=2,
            context_mode="story",
            context_chars=96,
        )
        history = workbench.history_preview(request)["history"]
        self.assertEqual(history, (rows[0], rows[2]))
        trial = workbench.Trial(
            config={
                "endpoint": "http://localhost:8080/v1/chat/completions",
                "model": "test",
                "context_size": 2,
                "context_mode": "story",
            },
            text="そう",
            speaker="ミカ",
            history=history,
        )
        with patch("Mtool.translator._request", return_value=["是啊"]) as call:
            self.assertEqual(workbench.trial(trial)["translation"], "是啊")
            self.assertEqual(call.call_args.args[2], history)
        job = workbench.Job(doc["data"], speakers=speakers, source_id=doc["source_id"])
        self.assertEqual(job.checkpoint(True)["speakers"], speakers)
        self.assertEqual(job.checkpoint(True)["source_id"], doc["source_id"])
        write(self.map, {"events": []})
        self.assertNotEqual(GameFolder(self.root).load()["source_id"], doc["source_id"])
        self.assertRaises(ValueError, game.load)

    def test_sampling(self):
        c = build_config({"temperature": 0, "top_p": 0.3}, use_env=False)
        req = make_request("旅人だ。", c)
        self.assertEqual((req["temperature"], req["top_p"]), (0, 0.3))
        for k, v in [("temperature", 3), ("top_p", True), ("top_p", 1.1), ("top_p", -0.01)]:
            self.assertRaises(ValueError, build_config, {k: v}, False)
