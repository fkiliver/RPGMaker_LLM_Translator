"""Offline review of source/target pairs, using the same parser as translation."""

import re
import unicodedata
from collections import Counter

from Mtool.game_text import BREAK, RESOURCE, layout, signature, tokens, visible
from Mtool.glossary import units
from Mtool.semantics import RuleMismatch, automatic_locks, check_displayed_rules

_KANA = re.compile(r"[ぁ-ゖァ-ヺｦ-ﾟ]")
_NUM = re.compile(r"[+\-]?\d+(?:\.\d+)?%?")
_CANDIDATE = re.compile(r"[ァ-ヺ][ァ-ヺー・]{1,20}|[一-龥々]{1,6}(?=さん|くん|様|さま|ちゃん|先輩|先生)")
_DIRECTIONS = {"「": "」", "『": "』", "“": "”"}


_COLOR = r"(?:\\[Cc]\[\d{1,4}\]|</?color(?:=#[0-9A-Fa-f]{3,8})?>)"
_NAME = r"[^\W\d_][\w・·ー々]{0,19}"
_HEAD = re.compile(
    rf"^[ \t　]*{_COLOR}*(?:(?P<label>【)(?P<box>{_NAME})】|"
    rf"(?P<name>{_NAME}){_COLOR}*[ \t　]*(?P<quote>[「『“]))"
)
_ALIAS_NAME = re.compile(rf"^({_NAME})[（(][A-Za-zＡ-Ｚａ-ｚ][A-Za-zＡ-Ｚａ-ｚ .・'’-]{{0,48}}[)）]$")


def _speaker(text):
    """Only an explicit opening label. Never infer a speaker from a code argument."""
    if match := _HEAD.match(text):
        index = "name" if match["name"] else "box"
        return match[index], match.start(index), match.end(index), match["quote"] or match["label"]
    return None


def _locked_speaker(source, matches):
    if matches and (header := _speaker(source)):
        for a, b, term in matches:
            if term.lock and (a, b) == header[1:3]:
                return term.dst, header[3]
    return None


def speaker_plan(doc):
    """Replace only an unconfirmed leading speaker label, revalidating the entire row."""
    changes = {}
    for source, value in doc.data.items():
        if not value or source in doc.checked:
            continue
        header = _speaker(value)
        if not header or not _speaker(source):
            continue
        lock = _locked_speaker(source, list(doc.glossary.matches(source)))
        if not lock or header[3] != lock[1] or header[0] == lock[0] or not re.fullmatch(_NAME, lock[0]):
            continue
        proposal = value[: header[1]] + lock[0] + value[header[2] :]
        if not audit(source, proposal, doc.glossary)[0]:
            changes[source] = proposal
    return changes


def _normalized(name):
    return "".join(unit for _, _, unit in units(name))


def name_examples(data, names):
    """Collect observed translations for explicit speaker labels and standalone names."""
    scores = {key: Counter() for key, _ in names}
    forms = {}
    for name in scores:
        normalized = _normalized(name)
        forms[normalized] = name if normalized not in forms else None
    for src, dst in data.items():
        if not dst or src == dst:
            continue
        l, r = _speaker(src), _speaker(dst)
        if l and r and l[3] == r[3]:
            left, right = l[0], r[0]
        elif re.fullmatch(_NAME, src) and re.fullmatch(_NAME, dst):
            left, right = src, dst
        else:
            continue
        key = left if left in scores else forms.get(_normalized(left))
        if key and left != right:
            scores[key][right] += 1
    return {key: counter.most_common(8) for key, counter in scores.items() if counter}


def align(source, value):
    """QTextEdit normalizes line breaks. Reuse the source delimiters on save."""
    separators = iter(BREAK.findall(source))
    return BREAK.sub(lambda _: next(separators, "\n"), value)


def numbers(text):
    value = unicodedata.normalize("NFKC", text).replace("−", "-")
    value = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", value)
    return sorted(_NUM.findall(re.sub(r"(?<=\d)\s+%", "%", value)))


def audit(source, target, glossary, *, limit=0, keep=False, spans=None):
    errors, hints = [], []
    if not target or not target.strip():
        return (), ()
    if "\0" in target or re.search(r"</?think>", target, re.I):
        errors.append("输出含异常字符或思考标签")
    if spans is None:
        spans = list(tokens(source))
    ref = [source[t.start : t.end] for t in spans if t.kind != "break"]
    translated = list(tokens(target, ref))
    if any(t.kind == "broken" for t in spans + translated):
        errors.append("反引号、变量或调用未闭合")
    if BREAK.findall(source) != BREAK.findall(target) or layout(source, spans=spans) != layout(
        target, ref, spans=translated
    ):
        errors.append("控制符、标签或换行有变化")
    if any(
        a != b and (RESOURCE.search(a.strip()) or RESOURCE.search(b.strip()))
        for a, b in zip(BREAK.split(source), BREAK.split(target))
    ):
        errors.append("资源路径有变化")
    left, right = visible(source, spans=spans), visible(target, reference=ref, spans=translated)
    if target != source:
        try:
            check_displayed_rules(left, right)
        except RuleMismatch:
            errors.append("数字条件、比例或正负号有变化")
        else:
            if [numbers(x) for x in BREAK.split(left)] != [numbers(x) for x in BREAK.split(right)]:
                hints.append("请核对数字或百分比")
        if _KANA.search(right):
            hints.append("译文含日文假名")
        a, b = left.strip(), right.strip()
        if len(a) > 1 and _DIRECTIONS.get(a[0]) == a[-1] and not (b.startswith(a[0]) and b.endswith(a[-1])):
            hints.append("对白引号有变化")
    elif not keep and left.strip():
        hints.append("原文和译文相同")
    matches = list(glossary.matches(source, spans))
    if lock := _locked_speaker(source, matches):
        head = _speaker(target)
        if head and head[0] != lock[0]:
            errors.append("锁定的说话人需为 · " + lock[0])
        elif not head:
            hints.append("请核对说话人位置")
    ranges = [(a, b, t.dst, t.info) for a, b, t in matches if t.lock]
    for a, b, value, _ in automatic_locks(source, spans, ranges, displayed=left):
        ranges.append((a, b, value, ""))
    if ranges:
        # Check order with respect to protected syntax, not just a substring in the target.
        position = cursor = 0
        for a, _b, expected, _ in sorted(ranges):
            while position < len(spans) and spans[position].end <= a:
                if position >= len(translated):
                    break
                cursor = max(cursor, translated[position].end)
                position += 1
            end = translated[position].start if position < len(translated) else len(target)
            at = target.find(expected, cursor, end)
            if at < 0:
                errors.append("专名或语言标签需保留 · " + expected)
                break
            cursor = at + len(expected)
    for _, _, term in matches:
        if not term.lock and term.dst not in right:
            hints.append(f"术语未命中 · {term.src} → {term.dst}")
            break
    if limit and any(
        sum(2 if unicodedata.east_asian_width(c) in "WFA" else 1 for c in line) > 2 * limit
        for line in BREAK.split(right)
    ):
        hints.append(f"超过参考行宽 {limit} 字")
    return tuple(errors), tuple(hints)


def candidates(keys, speakers, terms):
    """Propose only visible words. Never silently write inferred names to the glossary."""
    names, used = Counter(), set()
    for source in keys:
        plain = visible(source)
        seen = set()
        speaker = speakers.get(source)
        if speaker and visible(speaker).strip() == speaker and not signature(speaker):
            seen.add(speaker)
            used.add(speaker)
        if head := _speaker(source):
            seen.add(head[0])
            used.add(head[0])
        if match := _ALIAS_NAME.fullmatch(plain.strip()):
            seen.add(match[1])
            used.add(match[1])
        seen.update(m[0].strip("・") for m in _CANDIDATE.finditer(plain))
        names.update(n for n in seen if n and n not in terms and n.strip() == n and len(n) <= 32)
    return [
        (s, n)
        for s, n in sorted(names.items(), key=lambda p: (p[0] not in used, -p[1], p[0]))
        if s in used or n > 1
    ][:300]
