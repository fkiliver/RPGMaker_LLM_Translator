"""Build a deterministic, bounded queue for a second look at risky suggestions."""

from collections import Counter
from dataclasses import replace
from heapq import nsmallest

from ..quality import _normalized
from . import adjudicate
from .provider import ProviderError
from .types import Verdict


def ranked(items, snapshot, limit):
    """Only one reading of each distinct term/fact. Never rank on a previous verdict."""
    if not limit:
        return ()
    groups = {
        i: (p.kind, _normalized(p.source) if p.kind == "term" else p.source)
        for i, p in enumerate(items)
        if p.kind in ("term", "memory") and p.target.strip() and p.evidence
    }
    counts = Counter(groups.values())
    known = {_normalized(s) for s in snapshot.terms}

    def priority(i):
        kind, word = groups[i]
        p = items[i]
        existing = word in (known if kind == "term" else snapshot.notes)
        # Conflicting readings, overwrites and proposed locks affect many subsequent lines.
        return (
            counts[groups[i]] == 1,
            not existing,
            not p.lock,
            "复核" not in p.reason,
            p.confidence,
            -len(p.evidence),
            i,
        )

    representatives = {}
    for i, group in groups.items():
        if group not in representatives or priority(i) < priority(representatives[group]):
            representatives[group] = i
    return tuple(nsmallest(limit, representatives.values(), key=priority))


def verify(item, rows, snapshot, provider, cancelled):
    """Record a second opinion. Never replace a draft or weaken validation."""
    try:
        verdict = adjudicate.check(
            item, rows, snapshot.active_terms, snapshot.notes, provider, cancelled=cancelled
        )
    except (ProviderError, InterruptedError):
        raise
    except ValueError:
        # Invalid evidence or unsupported candidates should not prevent independent checks.
        verdict = Verdict("abstain", "", "未能核实原文依据或复查格式，请逐条核对。", (), 0)
    if cancelled():
        raise InterruptedError
    return replace(item, audit=verdict)
