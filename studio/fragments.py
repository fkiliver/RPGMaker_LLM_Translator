"""Recover an unambiguous single line from a fully translated MTool text box."""

from Mtool.game_text import BREAK, signature, tokens

from .quality import audit


def crosses_lines(text, reference=()):
    template = False
    for span in tokens(text, reference):
        raw = text[span.start : span.end]
        if span.kind == "broken":
            return True
        if raw == chr(96):
            template = not template
        if BREAK.search(raw) and (template or span.kind != "break"):
            return True
    return template


def fragment_plan(doc):
    pending = {s for s in doc.required if not doc.rows[s].done and not BREAK.search(s)}
    candidates, unsafe, waiting = {}, set(), set()
    for source, target in doc.data.items():
        if not BREAK.search(source):
            continue
        lines = BREAK.split(source)
        overlaps = pending.intersection(lines)
        if not overlaps:
            continue
        if not doc.rows[source].done:
            if not crosses_lines(source):
                waiting.update(overlaps)
            continue
        if (
            source == target
            or doc.rows[source].errors
            or crosses_lines(source)
            or crosses_lines(target, signature(source))
        ):
            unsafe.update(overlaps)
            continue
        for src, dst in zip(lines, BREAK.split(target)):
            if src not in pending:
                continue
            if (
                src == dst
                or not dst.strip()
                or candidates.get(src, dst) != dst
                or any(audit(src, dst, doc.glossary, limit=doc.options["line_limit"]))
            ):
                unsafe.add(src)
            else:
                candidates[src] = dst
    return {
        s: candidates[s] for s in doc.keys if s in candidates and s not in unsafe and s not in waiting
    }, waiting - unsafe
