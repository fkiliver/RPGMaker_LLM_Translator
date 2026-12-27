"""Local, resumable analysis runs. Never persist the connection or provider traffic."""

import json
import math
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from Mtool import projects

_APPLICATION = 0x53415231  # SAR1, separate from the shared projects database
_SCHEMA = """
CREATE TABLE runs (
    id TEXT PRIMARY KEY, scope TEXT NOT NULL, fingerprint TEXT NOT NULL,
    config TEXT NOT NULL, total INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running', proposals TEXT NOT NULL DEFAULT '[]',
    stats TEXT NOT NULL DEFAULT '{}', error TEXT NOT NULL DEFAULT '',
    rev INTEGER NOT NULL DEFAULT 0, updated INTEGER NOT NULL, size INTEGER NOT NULL
)
"""
_META = "id,scope,fingerprint,config,total,done,status,stats,error,rev,updated"
_STATUSES = {"running", "paused", "failed", "ready", "applied"}
HISTORY_LIMIT = 24
_RUNS = 256
_BUDGET = 128 * 1024**2
_PROPOSAL_BYTES = 8 * 1024**2
_CONFIG_BYTES = 1024**2
_STATS_BYTES = 16 * 1024
_ROW_BYTES = _CONFIG_BYTES + _STATS_BYTES + _PROPOSAL_BYTES + 32 * 1024
_INVALID = "助手任务记录格式无效。"
_LARGE = "助手任务记录过大，请缩小分析范围。"
_PRIVATE = re.compile(
    r"(?i)\x00|://|[a-z]:[\\/]|\\\\[^\\\s]+\\|(?:^|[\s\"'=（(：])(?:~|\.\.?)?/[^\s/]"
    r"|\.\.[\\/]|~\\|\\[\w .-]+\.[a-z]{1,8}\b"
    r"|(?<![a-z0-9])(?:sk[-_]|gsk_|ghp_|AIza[a-z0-9_-]{20})[a-z0-9_-]+|bearer\s+\S"
    r"|(?:api[ _-]?key|authorization|password|access[ _-]?token|secret|密钥)[\"']?\s*[:=：]"
    r"|\{\s*[\"'][^{}\"']+[\"']\s*:"
    r"|(?:raw[_ -]?(?:request|response)|request[_ -]?body|response[_ -]?body)\s*[:=]"
)
_HIDDEN_STAT = re.compile(
    r"(?i)key|secret|token(?!s\b)|auth|password|cookie|header|path|url|endpoint|root|folder"
    r"|prompt(?!_tokens$)|message|content|payload|raw|body|request|response|credential|connection"
    r"|traceback|密钥|路径|请求|响应"
)


class StoreError(ValueError):
    """The store or the requested record cannot be safely read."""


class ConflictError(RuntimeError):
    """A newer checkpoint already exists."""


def _number(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError(_INVALID)
    return value


def _text(value, limit=512):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(_INVALID)
    if _PRIVATE.search(value):
        raise ValueError("助手任务包含密钥、路径或接口报文，请移除后再保存。")
    return value


def _identifier(value):
    if not _text(value).strip() or "/" in value or "\\" in value:
        raise ValueError(_INVALID)
    return value


def _ids(values):
    if not isinstance(values, (list, tuple)) or len(values) > 200_000:
        raise ValueError(_INVALID)
    return [_number(value) for value in values]


def _config(data):
    if not isinstance(data, dict):
        raise TypeError(_INVALID)
    result = {}
    for key in (
        "instruction",
        "mode",
        "scope_mode",
        "focus",
        "model",
        "prompt_version",
        "structured",
        "reasoning",
    ):
        if key in data:
            result[key] = _text(data[key], 16_384 if key == "instruction" else 512)
    if "profile_hash" in data:
        if not re.fullmatch(r"[a-fA-F0-9]{64}", _text(data["profile_hash"])):
            raise ValueError(_INVALID)
        result["profile_hash"] = data["profile_hash"]
    for key in ("batch", "max_batches", "start", "end", "scene_size", "cross_checks"):
        if key in data:
            result[key] = _number(data[key])
    if "skills" in data:
        if not isinstance(data["skills"], (list, tuple)) or len(data["skills"]) > 64:
            raise ValueError(_INVALID)
        result["skills"] = [_text(name, 64) for name in data["skills"]]
    if "ids" in data:
        result["ids"] = _ids(data["ids"])
    return result


def _stats(data):
    if not isinstance(data, dict) or len(data) > 256:
        raise ValueError(_INVALID)
    result = {}
    for key, value in data.items():
        if not isinstance(key, str) or not re.fullmatch(r"[\w.-]{1,64}", key):
            continue
        if _HIDDEN_STAT.search(key) or _PRIVATE.search(key):
            continue
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(_INVALID)
        if type(value) in (int, float, bool) or (
            isinstance(value, str)
            and len(value) <= 512
            and not _PRIVATE.search(value)
            and not any(ch in value for ch in "{}\r\n")
        ):
            result[key] = value
    return result


def _proposal(item):
    if not isinstance(item, dict) or not {"kind", "source", "target"} <= item.keys():
        raise ValueError(_INVALID)
    result = {
        key: _text(item[key], 65_536)
        for key in ("kind", "source", "target", "reason", "category")
        if key in item
    }
    if "evidence" in item:
        result["evidence"] = _ids(item["evidence"])
    if "confidence" in item:
        value = item["confidence"]
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError(_INVALID)
        result["confidence"] = value
    if "lock" in item:
        if type(item["lock"]) is not bool:
            raise ValueError(_INVALID)
        result["lock"] = item["lock"]
    audit = item.get("audit")
    if audit is not None:
        if not isinstance(audit, dict) or audit.get("status") not in ("keep", "revise", "abstain"):
            raise ValueError(_INVALID)
        evidence = _ids(audit["evidence"])
        scanned = _number(audit["scanned"])
        if len(evidence) > min(scanned, 12) or len(evidence) != len(set(evidence)) or 0 in evidence:
            raise ValueError(_INVALID)
        if audit["status"] != "abstain" and not evidence:
            raise ValueError(_INVALID)
        result["audit"] = {
            "status": audit["status"],
            "target": _text(audit["target"], 128),
            "reason": _text(audit["reason"], 240),
            "evidence": evidence,
            "scanned": scanned,
        }
    return result


def _proposals(items):
    if not isinstance(items, list) or len(items) > 50_000:
        raise ValueError(_LARGE)
    return map(_proposal, items)


def _error(value):
    if not isinstance(value, str):
        raise TypeError(_INVALID)
    if len(value) > 600 or _PRIVATE.search(value) or any(ch in value for ch in "{}\r\n"):
        return "分析未完成，请检查模型设置后重试。"
    return value


def _encode(value, limit):
    try:
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        size = len(text.encode("utf-8"))
    except (ValueError, OverflowError):
        raise ValueError(_INVALID) from None
    if size > limit:
        raise ValueError(_LARGE)
    return text, size


def _encode_proposals(items):
    # Check the byte budget incrementally, before assembling the whole snapshot.
    chunks = []
    size = 2  # []
    for item in _proposals(items):
        text, length = _encode(item, _PROPOSAL_BYTES)
        size += length + bool(chunks)
        if size > _PROPOSAL_BYTES:
            raise ValueError(_LARGE)
        chunks.append(text)
    return "[" + ",".join(chunks) + "]", size


def _decode(row):
    data = dict(row)
    try:
        for name in ("id", "scope", "fingerprint"):
            _identifier(data[name])
        if (
            data["status"] not in _STATUSES
            or _number(data["done"]) > _number(data["total"])
            or not _number(data["updated"])
        ):
            raise ValueError
        _number(data["rev"])
        data["config"] = _config(json.loads(data["config"]))
        data["stats"] = _stats(json.loads(data["stats"]))
        data["error"] = _error(data["error"])
        if "proposals" in data:
            data["proposals"] = list(_proposals(json.loads(data["proposals"])))
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise StoreError("这条助手任务记录已损坏，无法恢复。") from None
    return data


def _now(db):
    # Preserve a unique newest-first ordering even for same-millisecond writes.
    latest = db.execute("SELECT max(updated) FROM runs").fetchone()[0] or 0
    return max(time.time_ns() // 1_000_000, _number(latest) + 1)


def _prune(db):
    """Keep the newest checkpoints in each scope, then enforce a total payload budget."""
    counts = {}
    retained = size = 0
    expired = []
    for key, scope, length in db.execute("SELECT id,scope,size FROM runs ORDER BY updated DESC"):
        _number(length)
        count = counts.get(scope, 0)
        if count >= HISTORY_LIMIT or retained >= _RUNS or size + length > _BUDGET:
            expired.append((key,))
        else:
            counts[scope] = count + 1
            retained += 1
            size += length
    db.executemany("DELETE FROM runs WHERE id=?", expired)


class Store:
    """One short-lived SQLite connection per operation, safe to share between workers."""

    def __init__(self, path=None):
        self.path = (
            Path(path) if path is not None else projects.location().with_name("assistant-runs.sqlite3")
        )

    @contextmanager
    def _transaction(self, *, write=False, create=False):
        path = self.path.absolute()
        db = None
        try:
            if projects._linked(path.parent) or any(
                projects._linked(Path(str(path) + suffix)) for suffix in ("", "-wal", "-shm", "-journal")
            ):
                raise StoreError("请使用本机应用数据目录保存助手任务。")
            if create:
                path.parent.mkdir(parents=True, exist_ok=True)
            elif not path.exists():
                yield None
                return
            # Opening an existing file read/write also lets SQLite recover a hot
            # rollback journal if the application died during a checkpoint.
            mode = "rwc" if create else "rw"
            db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, isolation_level=None, timeout=5)
            db.row_factory = sqlite3.Row
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _ROW_BYTES)
            db.execute("PRAGMA trusted_schema=OFF")
            if write:
                db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            app = db.execute("PRAGMA application_id").fetchone()[0]
            if not version and not app and not db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                if not create:
                    yield None
                    return
                db.execute(_SCHEMA)
                db.execute(f"PRAGMA application_id={_APPLICATION}")
                db.execute("PRAGMA user_version=1")
            elif app != _APPLICATION or version != 1:
                raise StoreError("助手任务库版本不匹配，请使用兼容版本。")
            yield db
            db.commit()
        except (sqlite3.Error, OSError, UnicodeError, OverflowError):
            raise StoreError("助手任务库不可用，请检查本机应用数据目录和磁盘空间。") from None
        finally:
            if db is not None:
                db.close()  # Rolls back the transaction if any step above failed.

    def create(self, scope: str, fingerprint: str, config: dict, total: int) -> str:
        _identifier(scope)
        _identifier(fingerprint)
        _number(total)
        config_json, size = _encode(_config(config), _CONFIG_BYTES)
        run_id = uuid.uuid4().hex
        with self._transaction(write=True, create=True) as db:
            db.execute(
                "INSERT INTO runs (id,scope,fingerprint,config,total,updated,size) VALUES (?,?,?,?,?,?,?)",
                (run_id, scope, fingerprint, config_json, total, _now(db), size + 4),
            )
            _prune(db)
        return run_id

    def save(
        self,
        run_id: str,
        *,
        done: int,
        status: str,
        proposals: list[dict],
        stats: dict,
        error: str = "",
        expected_rev: int | None = None,
        resolved_total: int | None = None,
    ) -> int:
        _number(done)
        if expected_rev is not None:
            _number(expected_rev)
        if not isinstance(status, str) or status not in _STATUSES:
            raise ValueError(_INVALID)
        items, item_size = _encode_proposals(proposals)
        counters, stat_size = _encode(_stats(stats), _STATS_BYTES)
        error = _error(error)
        size = item_size + stat_size + len(error.encode("utf-8"))
        with self._transaction(write=True) as db:
            row = (
                db and db.execute("SELECT done,total,status,rev FROM runs WHERE id=?", (run_id,)).fetchone()
            )
            if not row:
                raise KeyError("助手任务记录不存在或已删除。")
            if row["status"] not in _STATUSES or _number(row["done"]) > _number(row["total"]):
                raise StoreError(_INVALID)
            rev = _number(row["rev"]) + 1
            if (
                expected_rev is not None
                and expected_rev != row["rev"]
                or done < row["done"]
                or row["status"] == "applied"
            ):
                raise ConflictError("助手任务已在其他窗口更新，请重新载入。")
            # The optional verification queue can shrink only once candidates exist.
            total = row["total"] if resolved_total is None else _number(resolved_total)
            if done > total or total > row["total"]:
                raise ValueError(_INVALID)
            db.execute(
                """UPDATE runs SET done=?,total=?,status=?,proposals=?,stats=?,error=?,rev=?,updated=?,
                   size=length(CAST(config AS BLOB))+? WHERE id=?""",
                (done, total, status, items, counters, error, rev, _now(db), size, run_id),
            )
            _prune(db)
        return rev

    def load(self, scope: str, run_id: str) -> dict | None:
        with self._transaction() as db:
            if db is None:
                return None
            row = db.execute(
                f"SELECT {_META},proposals FROM runs WHERE scope=? AND id=?", (scope, run_id)
            ).fetchone()
        return _decode(row) if row else None

    def recent(self, scope: str, limit: int = 8) -> list[dict]:
        with self._transaction() as db:
            if db is None:
                return []
            rows = db.execute(
                f"SELECT {_META} FROM runs WHERE scope=? ORDER BY updated DESC LIMIT ?",
                (scope, min(_number(limit), HISTORY_LIMIT)),
            ).fetchall()
        return [_decode(row) for row in rows]

    def delete(self, scope: str, run_id: str, *, expected_rev: int | None = None):
        """Optional revision check protects changes made while a confirmation is open."""
        if expected_rev is not None:
            _number(expected_rev)
        with self._transaction(write=True) as db:
            if db is None:
                return
            deleted = db.execute(
                "DELETE FROM runs WHERE scope=? AND id=? AND (? IS NULL OR rev=?)",
                (scope, run_id, expected_rev, expected_rev),
            )
            if expected_rev is not None and not deleted.rowcount:
                raise ConflictError("助手任务已在其他窗口更新或删除。")
