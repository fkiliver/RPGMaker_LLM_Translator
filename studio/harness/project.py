"""Read-only views of one open document, with stable, user-visible 1-based line IDs."""

import json
import os
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256

from Mtool.context import boundary

from .types import Line


def _digest(*values):
    h = sha256()
    for value in values:
        h.update(
            json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        h.update(b"\0")
    return h.hexdigest()


def check_prompt(text, connection):
    if connection and connection.key:
        key = connection.key
        if (
            key == connection.model
            or key == text.strip()
            or len(key) >= 8
            and (key in text or key in connection.model)
        ):
            raise ValueError("请勿把密钥填入任务、问题或模型 ID。")


def profile_id(connection):
    """Bind continuation to the same destination. Never hash or persist a credential."""
    return _digest(connection.route, connection.model, connection.protocol, connection.profile)


def _issue_tags(row):
    # Errors can include provider diagnostics. Only send categories, never complete messages.
    if row.status == "失败":
        return ("翻译失败",)
    return tuple(row.errors + row.hints)


@dataclass(frozen=True)
class Snapshot:
    scope: str
    fingerprint: str
    engine: str
    lines: tuple[Line, ...]
    terms: dict
    notes: dict
    line_limit: int = 0
    glossary_enabled: bool = True

    @property
    def active_terms(self):
        return self.terms if self.glossary_enabled else {}

    @classmethod
    def capture(cls, workspace):
        doc = workspace.document
        if doc is None:
            raise ValueError("请先载入工程文本或翻译缓存。")
        identity = doc.key
        if not identity:
            if doc.origin:
                identity = ("file", os.path.normcase(os.path.abspath(doc.origin)))
            else:
                identity = ("temporary", workspace.name, _digest(doc.keys))
        if workspace.card:
            identity = ("project", workspace.card["id"], identity)
        scope = _digest(workspace.family, identity)
        bounds = set(doc.boundaries)
        scene = 1
        lines = []
        for i, src in enumerate(doc.keys, 1):
            if i > 1 and (src in bounds or boundary(src)):
                scene += 1
            lines.append(
                Line(
                    i,
                    src,
                    doc.data[src] or "",
                    doc.speakers.get(src, ""),
                    scene,
                    src in doc.checked,
                    _issue_tags(doc.rows[src]),
                )
            )
        options = workspace.policy if workspace.unity else doc.options
        fingerprint = _digest(
            scope,
            doc.data,
            doc.keys,
            sorted(doc.checked),
            doc.speakers,
            doc.boundaries,
            sorted(doc.failures),
            options,
        )
        return cls(
            scope,
            fingerprint,
            workspace.family,
            tuple(lines),
            deepcopy(workspace.terms),
            dict(workspace.notes),
            doc.options["line_limit"],
            not workspace.unity or workspace.policy["DictMode"] != "None",
        )

    @property
    def facts(self):
        return {
            "engine": self.engine,
            "total": len(self.lines),
            "translated": sum(map(translated, self.lines)),
            "issues": sum(bool(row.issues) for row in self.lines),
            "terms": len(self.terms),
            "memories": len(self.notes),
        }

    def line(self, number):
        if type(number) is not int or not 1 <= number <= len(self.lines):
            raise ValueError("引用的行号已失效，请从当前文本重新分析。")
        return self.lines[number - 1]

    def select(self, scope_mode="all", *, ids=(), start=1, end=None, focus="all"):
        rows = self.lines
        if scope_mode in ("selected", "visible", "sample"):
            if not isinstance(ids, (list, tuple)) or any(type(i) is not int for i in ids):
                raise ValueError("选区行号必须为正整数。")
            rows = tuple(self.line(i) for i in sorted(set(ids)))
        elif scope_mode == "scene":
            scene = self.line(start).scene
            rows = tuple(row for row in rows if row.scene == scene)
        elif scope_mode == "range":
            first = self.line(start).id
            last = self.line(len(rows) if end is None else end).id
            if first > last:
                raise ValueError("起始行不能大于结束行。")
            rows = rows[first - 1 : last]
        elif scope_mode not in ("all", "translated", "issues"):
            raise ValueError("请选择可用的文本范围。")
        if focus not in ("all", "translated", "issues"):
            raise ValueError("计划中的筛选范围无效。")
        if "issues" in (scope_mode, focus):
            rows = tuple(row for row in rows if row.issues)
        if "translated" in (scope_mode, focus):
            rows = tuple(filter(translated, rows))
        if not rows:
            raise ValueError("当前范围没有符合条件的文本，请检查筛选条件。")
        return rows


def translated(line):
    return bool(line.target.strip()) and (line.checked or line.target != line.source)
