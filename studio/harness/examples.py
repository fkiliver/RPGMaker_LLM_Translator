"""Recall approved examples from earlier batches of the current selection only."""

import re
from heapq import nlargest
from unicodedata import normalize

from ..quality import _speaker
from .types import Line

_LIMIT = 3
_LABEL = re.compile(r"^\s*([^\W\d_][\w・·ー々-]{0,23})\s*:(?!//)")
_WORD = re.compile(r"[ァ-ヺ][ァ-ヺー・]{1,24}|[一-鿿々]{2,12}|[a-z]{3,24}")
_PHRASE = re.compile(r"[一-鿿々]{1,8}[ぁ-ゖ]{1,3}[一-鿿々]{1,8}")
_COMMON = {
    "今日",
    "昨日",
    "明日",
    "本当",
    "自分",
    "今回",
    "会話",
    "台詞",
    "the",
    "and",
    "you",
    "are",
    "this",
    "that",
    "for",
    "with",
}


def _keys(line):
    # Search hints only. The runner projects visible text and validates both
    # sides of the selected examples before including them in a model request.
    text = normalize("NFKC", line.source[:512]).casefold()
    who = normalize("NFKC", line.speaker.strip()).casefold()
    if not who:
        if label := _speaker(text):
            who = label[0]
        elif label := _LABEL.match(text):
            who = label[1]
    # A separate speaker key survives many intervening mentions of the same
    # name. The unprefixed form also connects narration to dialogue.
    keys = {who, "@" + who} if who else set()
    for pattern in (_WORD, _PHRASE):
        for match in pattern.finditer(text):
            word = match[0]
            if word not in _COMMON:
                keys.add(word)
            if len(keys) >= 16:
                return who, tuple(keys)
    return who, tuple(keys)


def _pick(recent, index, speakers, wanted, before):
    # Lookup, deduplicate and rank a bounded number of hits per query term.
    # Include recency as the final tie-breaker regardless of dictionary order.
    pool = {entry[0].id: entry for entry in recent}
    for key in wanted:
        for entry in index.get(key, ()):
            pool[entry[0].id] = entry

    def rank(number):
        _, who, keys = pool[number]
        return who in speakers, len(wanted.intersection(keys)), number

    selected = nlargest(_LIMIT, (i for i in pool if i < before), key=rank)
    return tuple(pool[i][0] for i in sorted(selected))


def contexts(batches: list[tuple[Line, ...]]) -> list[tuple[Line, ...]]:
    """Return up to three earlier examples per batch, in original reading order.

    Only the latest three entries for each key are indexed. Each batch first
    queries the existing index and then publishes its approved lines. A scene
    break discards even the pending prefix of a batch spanning two scenes.
    """
    results = []
    scene = None
    index, recent = {}, ()
    for batch in batches:
        wanted, speakers, pending = set(), set(), []
        for line in batch:
            if line.scene != scene:
                scene = line.scene
                index.clear()
                recent = ()
                pending.clear()
            eligible = (
                line.checked is True
                and not line.issues
                and line.target
                and line.target.strip()
                and line.source.strip()
            )
            if not eligible and not recent:
                continue
            who, keys = _keys(line)
            if recent:
                wanted.update(keys)
                if who:
                    speakers.add(who)
            if eligible:
                pending.append((line, who, keys))
        if batch and recent:
            results.append(_pick(recent, index, speakers, wanted, min(line.id for line in batch)))
        else:
            results.append(())
        for entry in pending:
            recent = (*recent, entry)[-_LIMIT:]
            for key in entry[2]:
                index[key] = (*index.get(key, ()), entry)[-_LIMIT:]
    return results
