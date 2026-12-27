import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from Mtool import projects
from studio.harness import store
from studio.harness.store import ConflictError, Store, StoreError

CONFIG = {
    "skills": ["terms", "story"],
    "instruction": "沿用已确认的称谓",
    "mode": "model",
    "batch": 12,
    "max_batches": 8,
    "scope_mode": "selection",
    "focus": "all",
    "profile_hash": "1a" * 32,
    "structured": "auto",
    "reasoning": "default",
    "scene_size": 20,
    "model": "local/example",
    "start": 1,
    "end": 20,
    "ids": [1, 2, 9, 20],
    "prompt_version": "1",
}
PROPOSAL = {
    "kind": "term",
    "source": "星の鍵",
    "target": "星之钥",
    "reason": "门口和背包里都用这个名字",
    "evidence": [1, 9],
    "category": "道具",
    "confidence": 0.96,
    "lock": True,
}
STATS = {"calls": 2, "input_tokens": 123, "output_tokens": 15, "stage": "术语"}


class Checkpoints(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(temp, "助手 # 100%")
        self.enterContext(
            patch.dict(os.environ, {"LOCALAPPDATA": str(self.home), "XDG_STATE_HOME": str(self.home)})
        )
        self.store = Store()
        self.assertEqual(self.store.path.parent, self.home / "SakuraRPGTools")
        self.assertNotEqual(self.store.path, projects.location())

    def test_absent_database_has_no_read_side_effects(self):
        self.assertIsNone(self.store.load("a", "missing"))
        self.assertEqual(self.store.recent("a"), [])
        self.store.delete("a", "missing")
        with self.assertRaises(KeyError):
            self.store.save("missing", done=0, status="running", proposals=[], stats={})
        self.assertFalse(self.home.exists())

    def test_resume_after_partial_run_and_reopen(self):
        key = self.store.create("rpg:a", "source-1", CONFIG, 3)
        initial = self.store.load("rpg:a", key)
        self.assertEqual(initial["config"], CONFIG)
        self.assertEqual((initial["done"], initial["rev"], initial["status"]), (0, 0, "running"))
        self.assertEqual(initial["proposals"], [])
        patch_data = {
            "done": 1,
            "proposals": [dict(PROPOSAL, evidence=(1, 9))],
            "stats": STATS,
            "expected_rev": 0,
        }
        self.assertEqual(self.store.save(key, **patch_data, status="running"), 1)
        second = Store(self.store.path)
        resumed = second.load("rpg:a", key)
        self.assertEqual(resumed["proposals"], [PROPOSAL])
        self.assertEqual(resumed["stats"], STATS)
        self.assertEqual(resumed["fingerprint"], "source-1")
        self.assertGreater(resumed["updated"], initial["updated"])
        self.assertEqual(second.recent("rpg:a"), [{k: v for k, v in resumed.items() if k != "proposals"}])
        for rev, status in enumerate(("paused", "failed", "ready", "applied"), 1):
            error = "模型超时" if status == "failed" else ""
            patch_data.update(expected_rev=rev, done=min(rev, 3))
            self.assertEqual(second.save(key, **patch_data, status=status, error=error), rev + 1)
            self.assertEqual(self.store.load("rpg:a", key)["error"], error)
        with self.assertRaises(ConflictError):
            self.store.save(key, done=3, status="running", proposals=[], stats={})
        self.assertFalse(projects.location().exists())

    def test_scope_and_deletion_are_isolated(self):
        first = self.store.create("rpg:a", "fp", {}, 0)
        second = self.store.create("unity:a", "fp", {}, 0)
        self.assertIsNone(self.store.load("unity:a", first))
        self.store.delete("unity:a", first)
        self.assertEqual([row["id"] for row in self.store.recent("rpg:a")], [first])
        self.store.delete("rpg:a", first)
        self.assertIsNone(self.store.load("rpg:a", first))
        with self.assertRaises(KeyError):
            self.store.save(first, done=0, status="running", proposals=[], stats={})
        self.assertEqual(self.store.load("unity:a", second)["scope"], "unity:a")

    def test_existing_unrelated_database_is_never_adopted(self):
        legacy = projects.location()
        legacy.parent.mkdir(parents=True)
        with closing(sqlite3.connect(legacy, isolation_level=None)) as db:
            db.execute("CREATE TABLE projects (name TEXT)")
            db.execute("INSERT INTO projects VALUES ('keep me')")
        previous = legacy.read_bytes()
        with self.assertRaises(StoreError):
            Store(legacy).create("a", "fp", {}, 2)
        key = self.store.create("a", "fp", CONFIG, 2)
        self.store.delete("a", key)
        self.assertEqual(legacy.read_bytes(), previous)

    def test_recent_orders_by_last_checkpoint_even_when_clock_does_not_move(self):
        with patch.object(store.time, "time_ns", return_value=100_000_000):
            first, second, third = [self.store.create("a", "fp", {}, 2) for _ in range(3)]
            self.store.save(first, done=1, status="paused", proposals=[], stats={})
        self.assertEqual([row["id"] for row in self.store.recent("a", 2)], [first, third])
        self.assertEqual(self.store.recent("a", 0), [])
        self.assertEqual(self.store.load("a", second)["rev"], 0)

    def test_concurrent_initialization_and_compare_and_swap(self):
        start = Barrier(4, timeout=10)

        def create(i):
            start.wait()
            return Store().create("shared", f"fp{i}", {}, 5)

        def write(i):
            start.wait()
            try:
                self.store.save(
                    key, done=i, status="running", proposals=[PROPOSAL], stats={"calls": i}, expected_rev=0
                )
            except ConflictError:
                return None
            return i

        with ThreadPoolExecutor(max_workers=4) as pool:
            keys = list(pool.map(create, range(4)))
            self.assertEqual({row["id"] for row in self.store.recent("shared")}, set(keys))
            key = keys[0]
            winners = [i for i in pool.map(write, range(1, 5)) if i is not None]
        self.assertEqual(len(winners), 1)
        saved = self.store.load("shared", key)
        self.assertEqual((saved["rev"], saved["done"], saved["stats"]["calls"]), (1, winners[0], winners[0]))
        with self.assertRaises(ConflictError):
            self.store.save(key, done=5, status="ready", proposals=[], stats={}, expected_rev=0)
        with self.assertRaises(ConflictError):
            self.store.save(key, done=0, status="paused", proposals=[], stats={})
        self.assertEqual(self.store.load("shared", key), saved)

    def test_interrupted_write_rolls_back_progress_and_suggestions(self):
        key = self.store.create("a", "fp", {}, 2)
        self.store.save(key, done=1, status="paused", proposals=[PROPOSAL], stats=STATS)
        before = self.store.load("a", key)
        # Interrupt after the UPDATE has executed but before the transaction can commit.
        with patch.object(store, "_prune", side_effect=InterruptedError), self.assertRaises(StoreError):
            self.store.save(key, done=2, status="ready", proposals=[], stats={})
        self.assertEqual(Store().load("a", key), before)
        self.assertEqual(
            self.store.save(key, done=2, status="ready", proposals=[], stats={}, expected_rev=1), 2
        )

    def test_only_task_fields_reach_disk(self):
        secrets = {
            "api_key": "sk-forbidden",
            "connection": {"key": "never-write"},
            "path": r"C:\private-game\file.json",
            "endpoint": "https://private-server.invalid/v1",
            "request": "private-request",
            "raw_response": "private-response",
            "headers": {"Authorization": "Bearer secret"},
        }
        key = self.store.create("a", "fp", {**CONFIG, **secrets}, 2)
        self.store.save(
            key,
            done=1,
            status="failed",
            proposals=[{**PROPOSAL, **secrets}],
            stats={**STATS, **secrets, "extra": "Authorization: Bearer secret"},
            error="不应保留 " + secrets["path"],
        )
        saved = self.store.load("a", key)
        self.assertEqual(saved["config"], CONFIG)
        self.assertEqual(saved["stats"], STATS)
        self.assertEqual(saved["proposals"], [PROPOSAL])
        raw = self.store.path.read_bytes()
        for marker in (b"sk-forbidden", b"never-write", b"private-", b"Bearer", b"secret"):
            self.assertNotIn(marker, raw)
        for value in (
            "sk-private-token",
            r"D:\folder\file",
            "/home/person/key",
            r"\\server\share\folder",
            "/key.txt",
            '{"messages":[{}]}',
            '{"terms":[{"source":"do not persist"}]}',
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.store.create("a", "fp", {"instruction": value}, 1)
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.store.save(
                    key, done=2, status="ready", stats={}, proposals=[dict(PROPOSAL, reason=value)]
                )
        self.assertEqual(self.store.load("a", key), saved)

    def test_bad_values_and_size_limits_leave_previous_checkpoint_intact(self):
        key = self.store.create("a", "fp", {}, 2)
        before = self.store.load("a", key)
        good = {"done": 1, "status": "running", "proposals": [PROPOSAL], "stats": STATS}
        for change in (
            {"done": 3},
            {"done": -1},
            {"done": True},
            {"status": "unknown"},
            {"stats": {"score": float("nan")}},
            {"proposals": [{}]},
            {"proposals": [dict(PROPOSAL, evidence=["bad"])]},
            {"proposals": [dict(PROPOSAL, confidence=float("inf"))]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.store.save(key, **{**good, **change})
        for limit in ("_PROPOSAL_BYTES", "_STATS_BYTES"):
            with patch.object(store, limit, 32), self.assertRaises(ValueError):
                self.store.save(key, **good)
        with patch.object(store, "_CONFIG_BYTES", 32), self.assertRaises(ValueError):
            self.store.create("a", "fp", CONFIG, 2)
        self.assertEqual(self.store.load("a", key), before)

    def test_retention_by_scope_database_and_bytes(self):
        with patch.object(store, "HISTORY_LIMIT", 2), patch.object(store, "_RUNS", 3):
            ids = [self.store.create("a", "fp", {}, 1) for _ in range(3)]
            self.assertEqual([r["id"] for r in self.store.recent("a", 99)], ids[:0:-1])
            self.assertIsNone(self.store.load("a", ids[0]))
            self.store.create("b", "fp", {}, 1)
            self.store.create("c", "fp", {}, 1)
            self.assertEqual([r["id"] for r in self.store.recent("a")], [ids[-1]])
            with patch.object(store, "_BUDGET", 6):
                last = self.store.create("b", "fp", {}, 1)
                self.assertEqual([r["id"] for r in self.store.recent("b")], [last])
                self.assertEqual(self.store.recent("c"), [])
                self.assertEqual(self.store.recent("a"), [])

    def test_corrupt_payload_or_incompatible_database_fails_closed(self):
        key = self.store.create("a", "fp", {}, 1)
        with closing(sqlite3.connect(self.store.path, isolation_level=None)) as db:
            for bad_json in ("malformed-sensitive-content", "[{}]", "[]\0", '{"sensitive":1}', "[null]"):
                db.execute("UPDATE runs SET proposals=?", (bad_json,))
                with self.assertRaises(StoreError) as caught:
                    self.store.load("a", key)
                self.assertNotIn("sensitive", str(caught.exception))
            db.execute("UPDATE runs SET proposals='[]',stats=?", ('{"calls":NaN}',))
            with self.assertRaises(StoreError):
                self.store.recent("a")
            db.execute("PRAGMA user_version=7")
            with self.assertRaises(StoreError):
                self.store.create("a", "fp", {}, 1)
            self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone()[0], 1)
        self.store.path.write_bytes(b"unreadable-db")
        with self.assertRaises(StoreError):
            self.store.recent("a")
        with self.assertRaises(StoreError):
            self.store.create("a", "fp", {}, 1)
        self.assertEqual(self.store.path.read_bytes(), b"unreadable-db")
