import json
import sqlite3
from contextlib import closing

from support import Isolated, put, unity

from Mtool import projects
from studio.documents import CACHE_FORMAT, FORMAT, json_bytes
from studio.harness.project import Snapshot
from studio.harness.runner import Request, execute
from studio.harness.store import Store
from studio.workspace import Workspace, scan_folder

_DATA = {
    "宿屋を探して。": "",
    "明日は晴れですか？": None,
    "ここで待って。": "",
    "行きましょう。": "",
}
_ERROR = "provider-private-response-404 / sk-fake-never-persist"


class FailureRestore(Isolated):
    def rpg(self, name="RPG"):
        root = self.home / name
        put(root, "ManualTransFile.json", json_bytes(_DATA))
        return Workspace.open(scan_folder(root)[1])

    @staticmethod
    def fail(doc, *indices):
        for i in indices:
            src = doc.keys[i]
            doc.set(src, doc.data[src], error=_ERROR)

    def test_resume_all_and_issues_from_the_same_draft(self):
        ws = self.rpg()
        doc = ws.document
        self.fail(doc, 1, 3)
        ws.save()
        self.assertEqual(projects.read(*doc.key)["edits"], [])
        before = Snapshot.capture(ws)
        self.assertEqual([line.id for line in before.select("issues")], [2, 4])
        plans = [
            Request(scope_mode="all", batch=1, max_batches=1),
            Request(scope_mode="issues", batch=1, max_batches=1),
            Request(
                scope_mode="selected",
                ids=(4, 2, 1),
                focus="issues",
                batch=1,
                max_batches=1,
            ),
        ]
        paused = [execute(before, Store(), request=plan) for plan in plans]
        reopened = Workspace.open(ws.card)
        after = Snapshot.capture(reopened)
        self.assertEqual(after, before)
        self.assertEqual(reopened.document.stats(), doc.stats())
        self.assertEqual(reopened.document.progress(), doc.progress())
        self.assertEqual(
            reopened.document.failures, {doc.keys[i]: "翻译失败" for i in (1, 3)}
        )
        for plan, record in zip(plans, paused, strict=True):
            with self.subTest(scope=plan.scope_mode):
                self.assertEqual((record["status"], record["done"]), ("paused", 1))
                self.assertEqual(plan.rows(after), plan.rows(before))
                resumed = execute(after, Store(), resume=record["id"])
                self.assertEqual(
                    (resumed["done"], resumed["total"]), (2, len(plan.rows(before)))
                )
        self.assertNotIn(_ERROR.encode(), projects.location().read_bytes())
        self.assertNotIn(doc.keys[1].encode(), projects.location().read_bytes())
        self.assertNotIn(_ERROR.encode(), doc.progress())

    def test_repair_changes_scope_even_when_text_unchanged_and_rejects_stale_save(self):
        ws = self.rpg()
        self.fail(ws.document, 0, 2)
        ws.save()
        old = Workspace.open(ws.card)
        snap = Snapshot.capture(ws)
        task = execute(
            snap, Store(), request=Request(scope_mode="issues", batch=1, max_batches=1)
        )
        ws.document.set(ws.document.keys[0], "")
        ws.save()
        self.fail(old.document, 1)
        with self.assertRaises(projects.Conflict):
            old.save()
        again = Workspace.open(ws.card)
        self.assertEqual(again.document.data, old.document.data)
        new = Snapshot.capture(again)
        self.assertEqual([line.id for line in new.select("issues")], [3])
        with self.assertRaisesRegex(ValueError, "已变化"):
            execute(new, Store(), resume=task["id"])
        again.document.set(again.document.keys[2], "")
        again.save()
        self.assertFalse(Workspace.open(ws.card).document.failures)
        self.assertEqual(Snapshot.capture(Workspace.open(ws.card)).facts["issues"], 0)

    def test_marks_belong_to_one_project_and_revision_and_survive_unrelated_edits(self):
        ws = self.rpg()
        self.fail(ws.document, 0)
        ws.save()
        ws.document.set(ws.document.keys[-1], "出发吧。")
        ws.save()
        self.assertEqual(
            Workspace.open(ws.card).document.failures, {ws.document.keys[0]: "翻译失败"}
        )
        self.assertFalse(self.rpg("other").document.failures)
        ws.document.origin.write_bytes(json_bytes({**_DATA, "新しい": ""}))
        new = Workspace.open(ws.card)
        self.assertTrue(new.document.has_previous)
        self.assertFalse(new.document.failures)
        self.assertNotIn(ws.document.keys[0], new.document.previous())

    def test_unity_marks_follow_source_and_original_not_position(self):
        root = unity(self.home / "Unity")
        card = scan_folder(root)[1]
        ws = Workspace.open(card, bundle=self.bundle)
        self.fail(ws.document, 0, 1)
        ws.save()
        self.assertEqual(
            Snapshot.capture(Workspace.open(card, bundle=self.bundle)),
            Snapshot.capture(ws),
        )
        ws.document.origin.write_bytes(
            "新しい=新增\n残金は20円以上=已更新\nこんにちは=你好\n".encode()
        )
        reopened = Workspace.open(card, bundle=self.bundle)
        self.assertEqual(reopened.document.failures, {"こんにちは": "翻译失败"})
        self.assertEqual(reopened.document.rows["こんにちは"].status, "失败")
        self.assertNotEqual(
            Snapshot.capture(reopened).fingerprint, Snapshot.capture(ws).fingerprint
        )

    def test_legacy_count_only_saves_do_not_guess_or_reuse_marks(self):
        ws = self.rpg()
        doc = ws.document
        counts = {"done": 0, "total": len(doc.keys), "alerts": 1, "failures": 1}
        projects.save(*doc.key, doc.rev, [], **counts)
        ws = Workspace.open(ws.card)
        self.assertFalse(ws.document.failures)
        self.fail(ws.document, 2)
        ws.save()
        # An older client can advance the revision without knowing the optional table.
        with closing(sqlite3.connect(projects.location(), isolation_level=None)) as db:
            db.execute("UPDATE drafts SET rev=rev+1")
        self.assertFalse(Workspace.open(ws.card).document.failures)
        self.assertEqual(set(projects.read(*doc.key)), {"rev", "edits", "options"})

    def test_failed_commit_rolls_back_new_markers_and_row_edits_together(self):
        ws = self.rpg()
        self.fail(ws.document, 0)
        ws.save()
        before = Snapshot.capture(ws)
        doc = ws.document
        doc.set(doc.keys[0], "寻找旅店。")
        self.fail(doc, 2)
        with closing(sqlite3.connect(projects.location(), isolation_level=None)) as db:
            db.execute(
                "CREATE TRIGGER reject_edit BEFORE INSERT ON edits BEGIN SELECT RAISE(ABORT, 'test'); END"
            )
        with self.assertRaises(ValueError):
            ws.save()
        self.assertTrue(doc.unsaved)
        reopened = Workspace.open(ws.card)
        self.assertEqual(reopened.document.rev, doc.rev)
        self.assertEqual(Snapshot.capture(reopened), before)

    def test_portable_progress_preserves_only_markers_and_validates_them(self):
        for fmt, rows in (
            (FORMAT, [["今日は？", "", False], ["港へ行く", "", False]]),
            (
                CACHE_FORMAT,
                [
                    ["今日は？", "今天？", "今天？", False],
                    ["港へ行く", "去港口", "去港口", False],
                ],
            ),
        ):
            with self.subTest(fmt=fmt):
                path = put(
                    self.home,
                    "progress.json",
                    json_bytes({"format": fmt, "rows": rows}),
                )
                ws = Workspace.file(path)
                self.assertFalse(ws.document.failures)
                self.fail(ws.document, 0)
                path.write_bytes(ws.document.progress())
                self.assertNotIn(_ERROR.encode(), path.read_bytes())
                reopened = Workspace.file(path)
                self.assertEqual(Snapshot.capture(reopened), Snapshot.capture(ws))
                self.assertEqual(reopened.document.failures, {"今日は？": "翻译失败"})
                data = json.loads(path.read_bytes())
                for bad in ("今日は？", [None], ["不存在"], ["今日は？", "今日は？"]):
                    data["studio"]["failed"] = bad
                    path.write_bytes(json_bytes(data))
                    with self.assertRaisesRegex(ValueError, "失败行标记"):
                        Workspace.file(path)
