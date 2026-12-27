"""Engine-neutral editing, incremental quality counts and portable progress files."""

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass

from desktop import translation_cache as cache

from Mtool import projects
from Mtool.game_folder import read_json
from Mtool.game_text import needs_translation, tokens
from Mtool.glossary import Glossary
from Mtool.project_text import Settings

from .quality import align, audit

FORMAT = "RPGMaker-Workbench/1"
CACHE_FORMAT = "SakuraStudio-Cache/1"
BASE = {"context_mode": "story", "context_size": 8, "context_chars": 2048, "line_limit": 0}


def json_bytes(doc):
    return json.dumps(doc, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")


def _failure_mark(src, original):
    # Unity can reorder or replace cache entries without changing the draft key.
    # Both inputs exclude NUL, leaving a distinct encoding for None and "".
    return hashlib.sha256((src + "\0" + ("\0" if original is None else original)).encode()).digest()


def _failed_sources(doc, data):
    extra = doc.get("studio", {})
    failed = extra.get("failed", []) if isinstance(extra, dict) else None
    if (
        not isinstance(failed, list)
        or len(failed) > len(data)
        or any(not isinstance(s, str) or s not in data for s in failed)
        or len(set(failed)) != len(failed)
    ):
        raise ValueError("失败行标记与当前文本不一致。")
    return failed


def load_json(path):
    doc = read_json(path)[0]
    if not isinstance(doc, dict) or not doc:
        raise ValueError("请打开 MTool 原译文 JSON 或进度文件。")
    if doc.get("format") == CACHE_FORMAT:
        rows = doc.get("rows")
        if not isinstance(rows, list) or not rows:
            raise ValueError("缓存进度没有有效条目。")
        data, originals, checked = {}, {}, []
        for row in rows:
            if (
                not isinstance(row, list)
                or len(row) != 4
                or not all(isinstance(v, str) for v in row[:3])
                or not row[0].strip()
                or row[0] in data
                or type(row[3]) is not bool
                or any("\0" in v for v in row[:3])
                or row[3]
                and not row[2].strip()
            ):
                raise ValueError("缓存进度包含重复或无效的条目。")
            src, before, after, ok = row
            originals[src], data[src] = before, after
            if ok:
                checked.append(src)
        terms = doc.get("terms", {})
        Glossary.from_dict(terms)
        options = {"terms": terms, "story_notes": doc.get("story_notes", {})}
        return {
            "unity": True,
            "data": data,
            "original": originals,
            "identical": checked,
            "options": options,
            "failed": _failed_sources(doc, data),
        }
    if doc.get("format") != FORMAT:
        if not all(v is None or isinstance(v, str) for v in doc.values()):
            raise ValueError("请打开 MTool 对照表。MV / MZ 的地图数据请通过游戏目录提取。")
        return {"data": doc}
    data, checked = {}, []
    rows = doc.get("rows")
    if not isinstance(rows, list) or not rows:
        raise ValueError("进度文件没有有效条目。")
    for row in rows:
        if (
            not isinstance(row, list)
            or len(row) != 3
            or not isinstance(row[0], str)
            or row[0] in data
            or row[1] is not None
            and not isinstance(row[1], str)
            or type(row[2]) is not bool
            or row[2]
            and row[0] != row[1]
        ):
            raise ValueError("进度文件存在无效或重复的条目。")
        data[row[0]] = row[1]
        if row[2]:
            checked.append(row[0])
    boundaries, speakers = doc.get("boundaries", []), doc.get("speakers", {})
    if (
        not isinstance(boundaries, list)
        or len(boundaries) > len(rows)
        or any(not isinstance(x, str) or x not in data for x in boundaries)
        or not isinstance(speakers, dict)
        or any(
            s not in data or not isinstance(v, str) or not 0 < len(v) <= 64 or re.search(r"[\0\r\n]", v)
            for s, v in speakers.items()
        )
    ):
        raise ValueError("说话人或分段标记与原文不匹配。")
    stamp = doc.get("source_id")
    if stamp is not None and (not isinstance(stamp, str) or not re.fullmatch("[0-9a-f]{64}", stamp)):
        raise ValueError("源文件标识无效。")
    failed = _failed_sources(doc, data)
    extra = doc.get("studio", {})
    reviewed = extra.get("reviewed", [])
    if (
        not isinstance(reviewed, list)
        or len(reviewed) > len(data)
        or any(not isinstance(k, str) or k not in data or not (data[k] or "").strip() for k in reviewed)
    ):
        raise ValueError("校对标记与当前文本不一致。")
    options = extra.get("options")
    if options is not None:
        options = Settings.model_validate(options).model_dump()
        Glossary.from_dict(options["terms"])
    return {
        "data": data,
        "identical": checked + reviewed,
        "failed": failed,
        "boundaries": boundaries,
        "speakers": speakers,
        "source_id": stamp,
        "options": options,
    }


@dataclass(frozen=True, slots=True)
class Row:
    status: str
    errors: tuple
    hints: tuple
    done: bool
    modified: bool

    @property
    def alert(self):
        return bool(self.errors or self.hints)


class Document:
    """The GUI owns this object. Workers get independent copies of translation inputs."""

    def __init__(self, source, *, unity=False, key=None, options=None, origin=None):
        self.unity, self.key, self.origin = unity, key, origin
        self.source_id = source.get("source_id")
        self.boundaries = tuple(source.get("boundaries", []))
        self.speakers = source.get("speakers", {})
        self.data = source["data"]
        if any("\0" in s or t and "\0" in t for s, t in self.data.items()):
            raise ValueError("原文或译文含空字符。")
        try:
            for s, t in self.data.items():
                s.encode("utf-8")
                if t:
                    t.encode("utf-8")
        except UnicodeError:
            raise ValueError("原文或译文含无效 Unicode。") from None
        self.keys = list(self.data)
        self.index = {s: i for i, s in enumerate(self.keys)}
        self.original = source.get("original", self.data).copy()
        if not key:
            options = options or source.get("options")
        self.checked = set(source.get("identical", ()))
        self.failures, self.dirty, self.rev = {}, set(), 0
        self.skipped = source.get("skipped", 0)
        self.has_previous = self.unsaved = False
        self.old_cache_keys = set()
        self.settings_dirty = False
        self.position = None
        if key:
            self.position = projects.review_position(*key)
            saved = projects.read(*key, include_failures=True)
            self.rev = saved["rev"]
            marks = saved.get("failure_marks")
            if marks:
                self.failures = {
                    s: "翻译失败" for s in self.keys if _failure_mark(s, self.original[s]) in marks
                }
            for src, initial, value, ok in saved["edits"]:
                if src not in self.original or self.original[src] != initial:
                    if unity:
                        self.old_cache_keys.add(src)
                        continue
                    raise ValueError("已保存的原文与输入不匹配，请重新选择文件。")
                self.data[src] = value
                if ok:
                    self.checked.add(src)
            if not unity:
                prior = projects.prior_version(*key)
                self.has_previous = prior is not None
                options = saved["options"] if self.rev else (prior or {}).get("options")
        else:
            self.failures = dict.fromkeys(source.get("failed", ()), "翻译失败")
        self.required = set(self.keys) if unity else set()
        self.apply_options({**BASE, "terms": {}, **(options or {})}, changed=False)

    def remember(self, source):
        if not self.key or source not in self.index or not self.rev:
            return
        position = self.index[source], hashlib.sha256(source.encode()).hexdigest()
        if self.position != position:
            projects.review_position(*self.key, update=position)
            self.position = position

    def resume(self):
        if self.position:
            i, fingerprint = self.position
            if (
                isinstance(i, int)
                and 0 <= i < len(self.keys)
                and hashlib.sha256(self.keys[i].encode()).hexdigest() == fingerprint
            ):
                return self.keys[i]
        return next(
            (src for src in self.keys if src in self.required and not self.rows[src].done),
            self.keys[0] if self.keys else None,
        )

    def apply_options(self, options, *, changed=True):
        config = Settings.model_validate(options).model_dump()
        glossary = Glossary.from_dict(config["terms"])
        self.options, self.glossary = config, glossary
        self.rows, self.counts = {}, Counter()
        for src in self.keys:
            spans = None
            if not changed and not self.unity:
                spans = list(tokens(src))
                if needs_translation(src, spans=spans):
                    self.required.add(src)
            self._rate(src, spans)
        if changed:
            self.settings_dirty = True
            self.unsaved = True

    def _inspect(self, src, spans=None):
        dst = self.data[src]
        ok = src in self.checked
        changed = self.original[src] != dst
        translated = bool(dst and dst.strip() and (self.unity or src != dst or ok))
        if src not in self.required and not translated:
            return Row("跳过", (), (), False, changed)
        if translated:
            errors, hints = audit(
                src, dst, self.glossary, limit=self.options["line_limit"], keep=ok, spans=spans
            )
        elif self.unity:
            errors, hints = ("译文为空",), ()
        else:
            broken = any(t.kind == "broken" for t in (tokens(src) if spans is None else spans))
            errors, hints = (("原文包含未闭合的调用或标记",) if broken else ()), ()
        if ok:
            hints = ()
        if src in self.failures:
            errors = (self.failures[src],) + errors
        completed = ok and translated if self.unity else translated and src in self.required
        if errors:
            state = "失败" if src in self.failures else "需修正"
        elif hints:
            state = "待复核"
        elif ok:
            state = "保留原文" if src == dst and not self.unity else "已校对"
        elif self.unity:
            state = "已修改" if changed else "待校对"
        else:
            state = "已翻译" if translated else "待翻译"
        return Row(state, errors, hints, completed, changed)

    def _rate(self, src, spans=None):
        def count(row, step):
            for k, value in (
                ("done", row.done),
                ("alerts", row.alert),
                ("errors", bool(row.errors)),
                ("modified", row.modified),
                ("pending", src in self.required and not row.done),
            ):
                self.counts[k] += step * int(value)

        if src in self.rows:
            count(self.rows[src], -1)
        self.rows[src] = self._inspect(src, spans)
        count(self.rows[src], 1)

    def set(self, src, value, checked=False, error=None):
        if src not in self.data:
            raise ValueError("原文已发生变化。")
        if checked and (not value or not value.strip()):
            raise ValueError("请先填写译文。")
        if error:
            self.failures[src] = error
        else:
            self.failures.pop(src, None)
        self.checked.discard(src)
        if checked:
            self.checked.add(src)
        self.data[src] = value
        self.dirty.add(src)
        self.unsaved = True
        self._rate(src)

    def stats(self):
        return {
            "done": self.counts["done"],
            "total": len(self.required),
            "alerts": min(len(self.required), self.counts["alerts"]),
            "modified": self.counts["modified"] if self.unity else 0,
            "failures": len(self.failures),
        }

    def commit(self, *, exported=False, force=False, strategy_options=None, strategy_rev=None,
               expected_strategy_rev=None):
        if not self.key or not (self.unsaved or force or exported):
            return None
        changes = [(s, self.original[s], self.data[s], s in self.checked) for s in self.dirty]
        result = projects.save(
            *self.key,
            self.rev,
            changes,
            exported=exported,
            options=None if self.unity else self.options,
            strategy_options=strategy_options,
            strategy_rev=strategy_rev,
            expected_strategy_rev=expected_strategy_rev,
            failure_marks=[_failure_mark(s, self.original[s]) for s in self.failures],
            **self.stats(),
        )
        self.rev = result["rev"]
        self.dirty.clear()
        self.unsaved = self.settings_dirty = False
        return result["project"]

    def previous(self):
        if not self.key or not self.has_previous:
            raise ValueError("没有可复用的历史版本。")
        return {s: value for s, _, value, _ in projects.read(*self.key, previous=True)["edits"]}

    def proposal(self, previous):
        result = {}
        for src, value in previous.items():
            if src not in self.data or not value or not value.strip() or self.data[src] == value:
                continue
            if self.unity:
                if self.rows[src].modified or src in self.checked:
                    continue
            elif src not in self.required or self.rows[src].done or value == src:
                continue
            candidate = align(src, value)
            if not audit(src, candidate, self.glossary)[0]:
                result[src] = candidate
        return result

    def progress(self):
        extra = {"failed": [s for s in self.keys if s in self.failures]} if self.failures else {}
        if self.unity:
            doc = {
                "format": CACHE_FORMAT,
                "terms": self.options["terms"],
                "story_notes": self.options.get("story_notes", {}),
                "rows": [[s, self.original[s], v, s in self.checked] for s, v in self.data.items()],
            }
            if extra:
                doc["studio"] = extra
            return json_bytes(doc)
        doc = {"format": FORMAT, "rows": [[s, v, v == s and s in self.checked] for s, v in self.data.items()]}
        doc["studio"] = {
            **extra,
            "options": self.options,
            "reviewed": [s for s in self.keys if s in self.checked and self.data[s] != s],
        }
        if self.boundaries:
            doc["boundaries"] = self.boundaries
        if self.speakers:
            doc["speakers"] = self.speakers
        if self.source_id:
            doc["source_id"] = self.source_id
        return json_bytes(doc)

    def validated(self):
        # Never export invalid edits. Unchanged Unity cache lines are not part of the patch.
        for src, row in self.rows.items():
            value = self.data[src]
            if self.unity and not row.modified:
                continue
            if not self.unity and (not value or not value.strip() or value == src):
                continue
            if row.errors:
                raise ValueError(f"第 {self.index[src] + 1} 条需修正 · {row.errors[0]}。可先另存进度。")
        return self.data

    def patch(self):
        self.validated()
        return cache.patch((s, self.data[s] or "") for s in self.keys if self.rows[s].modified)
