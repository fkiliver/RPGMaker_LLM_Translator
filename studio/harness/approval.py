"""Validate edited suggestions and stage a reversible, isolated project transaction."""

import re
import unicodedata
from collections import Counter
from copy import copy, deepcopy
from dataclasses import asdict, dataclass, replace

from Mtool.game_text import signature
from Mtool.glossary import Glossary
from Mtool.story_notes import validate_notes, visible_story_text

from ..quality import _normalized, align
from .project import Snapshot
from .review import valid_edit
from .runner import Request, proposals
from .store import ConflictError, StoreError
from .term_boundaries import locate, project

KINDS = {"term": "术语", "memory": "记忆", "edit": "译文"}
_NAME = re.compile(r"\w[\w ·・'’\-]*")


def key(item):
    return item.kind, _normalized(item.source) if item.kind == "term" else item.source


def existing(item, snapshot):
    if item.kind == "term":
        old = snapshot.terms.get(item.source)
        return old[0] if isinstance(old, list) else old or ""
    if item.kind == "memory":
        return snapshot.notes.get(item.source, "")
    return snapshot.line(item.evidence[0]).target if item.evidence else ""


def flags(items, snapshot):
    """Advisory labels. All changes are revalidated at approval time."""
    counts = Counter(map(key, items))
    aliases = {_normalized(s) for s in snapshot.terms}
    values = []
    for p in items:
        if not p.target.strip():
            label = "待补译名"
        elif p.audit and p.audit.status != "keep":
            label = "有改写" if p.audit.status == "revise" else "证据不足"
        elif counts[key(p)] > 1:
            label = "多个建议"
        elif (p.kind == "term" and _normalized(p.source) in aliases) or (
            p.kind == "memory" and p.source in snapshot.notes
        ):
            label = "已有记录"
        elif p.kind == "edit":
            label = "需校对"
        elif p.confidence < 0.75 or "复核" in p.reason:
            label = "待复核"
        elif p.lock:
            label = "建议锁定"
        else:
            label = "新增"
        values.append(label)
    return values


def _evidence(p, snapshot, allowed, glossary):
    if not p.evidence or not all(i in allowed for i in p.evidence):
        raise ValueError("建议没有有效的选区出处。")
    for i in p.evidence:
        line = snapshot.line(i)
        if p.kind == "edit":
            ok = p.source == line.source and len(p.evidence) == 1
        elif p.kind == "term":
            name = _normalized(p.source)
            ok = (
                name == _normalized(line.speaker)
                or locate(name, _normalized(project(line.source)), glossary)[0] >= 0
            )
        else:
            ok = p.source in visible_story_text(line.source)
        if not ok:
            raise ValueError(f"第 {i} 行没有对应原文，请重新分析。")


def _guard_locks(snapshot, glossary, locks):
    """A global lock needs a local collision check even outside the model's excerpt."""
    if not locks:
        return
    for line in snapshot.lines:
        # Apply the same longest-match policy as translation. A longer entry can
        # shield a name from replacement, whereas a style tag is not a word break.
        hits = {term.src for _, _, term in glossary.matches(line.source) if term.src in locks}
        if not hits:
            continue
        visible = _normalized(project(line.source))
        for name in sorted(hits):
            if locate(_normalized(name), visible)[1]:
                raise ValueError(
                    f"第 {line.id} 行的「{name}」也出现在更长的词里。请取消锁定，或先在术语页区分长短词。"
                )


def _term(p, terms, aliases):
    for word in (p.source, p.target):
        plain = unicodedata.normalize("NFKC", word)
        if not 1 <= len(word) <= 64 or not _NAME.fullmatch(plain) or signature(word):
            raise ValueError("专名仅支持简短的显示文字，请去除控制符、脚本和标记。")
    if _normalized(p.source) in aliases and p.source not in terms:
        raise ValueError(f"词表中已有「{p.source}」的宽窄字符变体，请在术语页手动合并。")
    old = terms.get(p.source, "")
    info = old[1] if isinstance(old, list) and len(old) > 1 else ""
    if not old and re.fullmatch(r"[一-龥]{2,6}", p.category):
        info = p.category
    terms[p.source] = [p.target, info, "lock"] if p.lock else [p.target, info] if info else p.target


def _copy(ws):
    staged = copy(ws)
    staged.document = doc = copy(ws.document)
    for name in ("checked", "data", "dirty", "failures", "rows", "counts"):
        setattr(doc, name, getattr(doc, name).copy())
    staged.plan = None
    return staged


@dataclass(frozen=True)
class Undo:
    scope: str
    fingerprint: str
    options: dict
    rows: tuple
    session_dirty: bool
    draft_flags: tuple


@dataclass(frozen=True)
class Change:
    workspace: object
    undo: Undo | None
    warning: str = ""


def apply(workspace, record, store, selected, *, overwrite=False):
    """selected maps each checked row index to its (editable) proposal."""
    snapshot = Snapshot.capture(workspace)
    if (record["scope"], record["fingerprint"]) != (snapshot.scope, snapshot.fingerprint):
        raise ValueError("文本、术语或记忆已变化，请重新分析后再写入。")
    latest = store.load(snapshot.scope, record["id"])
    if not latest or latest["fingerprint"] != snapshot.fingerprint:
        raise ValueError("此分析不属于当前版本，请重新分析。")
    if latest["rev"] != record["rev"] or latest["status"] == "applied":
        raise ValueError("此任务已更新或删除，请刷新历史记录。")
    if not selected:
        raise ValueError("请先勾选要写入的建议。")
    originals = proposals(latest)
    request = Request.restore(latest["config"])
    allowed = {row.id for row in request.rows(snapshot)}
    seen = set()
    terms, notes = deepcopy(snapshot.terms), dict(snapshot.notes)
    aliases = {_normalized(s) for s in terms}
    original_glossary = Glossary.from_dict(snapshot.active_terms)
    locks = set()
    edits, written = [], []
    for index, p in selected.items():
        if type(index) is not int or not 0 <= index < len(originals):
            raise ValueError("请重新选择建议。")
        if {"term": "terms", "memory": "story", "edit": "review"}.get(p.kind) not in request.skills:
            raise ValueError("建议来源不属于该任务的执行计划。")
        original = originals[index]
        if (
            replace(original, target=p.target, lock=p.lock) != p
            or not isinstance(p.target, str)
            or not p.target.strip()
            or type(p.lock) is not bool
            or p.lock
            and p.kind != "term"
        ):
            raise ValueError("请检查建议来源和待补译名。")
        _evidence(p, snapshot, allowed, original_glossary)
        if key(p) in seen:
            raise ValueError(f"「{p.source[:30]}」只能选择一项建议。")
        seen.add(key(p))
        if p.kind != "edit" and existing(p, snapshot) and not overwrite:
            raise ValueError("覆盖原有术语或剧情记忆前请确认。")
        if p.kind == "term":
            p = replace(p, target=p.target.strip())
            _term(p, terms, aliases)
            if p.lock and terms[p.source] != snapshot.active_terms.get(p.source):
                locks.add(p.source)
        elif p.kind == "memory":
            p = replace(p, target=p.target.strip())
            notes[p.source] = p.target
        else:
            p = replace(p, target=align(p.source, p.target))
            edits.append(p)
        # A review applies to the old wording only. Never label a manual edit as corroborated.
        written.append(asdict(p if p.target == original.target else replace(p, audit=None)))

    glossary = Glossary.from_dict(terms if terms != snapshot.terms else snapshot.active_terms)
    _guard_locks(snapshot, glossary, locks)
    validate_notes(notes)
    for edit in edits:
        line = snapshot.line(edit.evidence[0])
        if not valid_edit(line, edit.target, glossary):
            raise ValueError(f"第 {line.id} 行未通过校验。请检查译文变化、专名、数字、标记和校对状态。")
    changed_terms = terms != snapshot.terms
    if not changed_terms and notes == snapshot.notes and not edits:
        raise ValueError("所选内容与工程相同，无需写入。")

    original_options = workspace.policy if workspace.unity else workspace.document.options
    staged = _copy(workspace)
    if changed_terms or notes != snapshot.notes:
        if workspace.unity:
            mode = original_options["DictMode"]
            if changed_terms and terms and mode == "None":
                mode = "MatchOriginalText"
            options = {**original_options, "Dict": terms, "DictMode": mode, "StoryNotes": notes}
        else:
            options = {**original_options, "terms": terms, "story_notes": notes}
        staged.set_options(options)
    doc = staged.document
    old = tuple((s, doc.data[s], s in doc.checked, doc.failures.get(s)) for s in (p.source for p in edits))
    for edit in edits:
        doc.set(edit.source, edit.target, checked=False)
    if not doc.key:
        staged.session_dirty = True
    undo = Undo(
        snapshot.scope,
        Snapshot.capture(staged).fingerprint,
        deepcopy(original_options),
        old,
        workspace.session_dirty,
        (
            workspace.document.unsaved,
            workspace.document.settings_dirty,
            workspace.document.dirty.copy(),
            workspace.policy_dirty,
        ),
    )
    staged.save(check_policy=True)
    warning = ""
    try:
        store.save(
            latest["id"],
            done=latest["done"],
            status="applied",
            proposals=written,
            stats={**latest["stats"], "count": len(written), "applied_to": undo.fingerprint},
            expected_rev=latest["rev"],
        )
    except (ConflictError, StoreError, KeyError, OSError, ValueError):
        # The authoritative project transaction already succeeded. Preserve its new revision.
        warning = (
            "工程已保存，任务历史未能同步。"
            if doc.key
            else "建议已用于当前临时文件，任务历史未能同步。请另存进度。"
        )
    return Change(staged, undo, warning)


def revert(workspace, undo):
    snap = Snapshot.capture(workspace)
    if undo is None or undo.scope != snap.scope or undo.fingerprint != snap.fingerprint:
        raise ValueError("工程已发生其他修改，无法直接撤销。")
    staged = _copy(workspace)
    current = workspace.policy if workspace.unity else workspace.document.options
    if current != undo.options:
        staged.set_options(deepcopy(undo.options))
    for src, value, checked, error in undo.rows:
        staged.document.set(src, value, checked, error)
    staged.session_dirty = undo.session_dirty
    if not staged.document.key:
        doc = staged.document
        doc.unsaved, doc.settings_dirty, dirty, policy_dirty = undo.draft_flags
        doc.dirty = dirty.copy()
        if not staged.card:
            staged.policy_dirty = policy_dirty
    staged.save(check_policy=True)
    return Change(staged, None)
