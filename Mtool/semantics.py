"""Visible, high-confidence game labels and numeric rules, independent of the model."""

import re

if __package__:
    from .game_text import BREAK, visible
else:
    from game_text import BREAK, visible

_LABEL = re.compile(r"日本語|にほんご|日本语|中文|简体中文|簡體中文|繁体中文|繁體中文|中文[（(][简簡繁][体體][）)]|中文[（(][簡简繁][）)]|中国語[（(][簡繁]体字?[）)]|英語|英语|English|Japanese|한국어|韓国語|Français|Español|Deutsch|Italiano|Português|Русский")
_ALIAS = re.compile(
    r"[（(][ \t　]*([A-Za-zＡ-Ｚａ-ｚ][A-Za-zＡ-Ｚａ-ｚ0-9０-９.'’＆&＋+·_-]{0,31}"
    r"(?:[ 　][A-Za-zＡ-Ｚａ-ｚ0-9０-９.'’＆&＋+·_-]{1,24}){0,3})[ \t　]*[）)]")


_GUARD = re.compile(
    r"(?<![0-9０-９.,，．])([+＋−－-]?[0-9０-９]+(?:[.．][0-9０-９]+)?[ \t]*[点分次秒人％%]?)(以上|以下|未満)"
    r"|(?<![0-9０-９.,，．])[0-9０-９]+(?:[.．][0-9０-９]+)?(?:[ \t]*[:：~～〜][ \t]*[0-9０-９]+(?:[.．][0-9０-９]+)?[％%]?|[％%])")


def compact_locks(source, ranges):
    """Keep a locked display name and adjacent alias in a single placeholder."""
    pending = None
    for start, end, value, note in sorted(ranges):
        if pending:
            a, b, dst, hint = pending
            if (b == start and hint.startswith("专名 ") and value == source[start:end] and
                    note.startswith("专名 ") and _ALIAS.fullmatch(value)):
                pending = a, end, dst + value, "专名 " + dst + value + hint[len("专名 " + dst):]
                continue
            yield pending
        pending = start, end, value, note
    if pending:
        yield pending


def automatic_locks(source, spans, locks, protect_rules=False, *, displayed=None):
    """Explicit glossary locks and opaque game syntax take precedence."""
    candidates = [(m.start(), m.end(), m[0], "专名 ") for m in _ALIAS.finditer(source)]
    if protect_rules:
        for m in _GUARD.finditer(source):
            if not m[2]:
                value = m[0]
            elif m[2] == "未満":
                value = "不足" + m[1]
            else:
                value = m[1] + "及" + m[2]
            candidates.append((m.start(), m.end(), value, "数值条件 "))
    if _LABEL.search(source):
        offset = 0
        for raw, line in zip(source.splitlines(keepends=True), BREAK.split(visible(source) if displayed is None else displayed)):
            label = line.strip()
            if _LABEL.fullmatch(label):
                for m in re.finditer(re.escape(label), raw):
                    candidates.append((offset + m.start(), offset + m.end(), label, "专名 "))
            offset += len(raw)
    if not candidates:
        return
    occupied = sorted([(s.start, s.end) for s in spans] + [(a, b) for a, b, *_ in locks])
    index = end = 0
    for a, b, value, kind in sorted(candidates):
        while index < len(occupied) and occupied[index][1] <= a:
            index += 1
        if a < end or index < len(occupied) and occupied[index][0] < b:
            continue
        note = kind + value
        if kind == "数值条件 ":
            note += "，直接保留这个标记"
        yield a, b, value, note
        end = b


_NARROW = str.maketrans("０１２３４５６７８９，．％－＋：～＜＞＝−　", "0123456789,.%-+:~<>=- ")
_DIGIT = re.compile("[0-9０-９]")
_QTY = re.compile(r"(?:[0-9]{1,3}(?:,[0-9]{3})+(?![0-9])|[0-9]+)(?:\.[0-9]+)?(?:[ \t]*%)?")
_UNIT = r"(?:ターン|レベル|ポイント|時間|小时|小時|秒钟|秒鐘|分钟|分鐘|回合|[点點分枚張张回次人名位把個个件本匹日天秒時时岁歳歲円元级級层層階倍体體颗顆种種万萬年月台只隻连連]|[Ll][Vv]\.?|[HhMm][Pp])?"
# Captures have the same order before and after the operand.
_OPS = ("ge", "le", "lt", "gt", "eq", "ne")
_BEFORE = re.compile(
    "(?:"
    "(大[于於]等[于於]|(?:大[于於]|高[于於]|超[过過])或等[于於]|(?:等[于於]|[达達]到)或(?:超[过過]|大[于於]|高[于於])|不[小低少][于於]|(?:至少|最少)(?:需要?|要)?(?:持有|[拥擁]?有|收集|[获獲]得|[击擊][败敗]|[达達]到)?|[达達]到?|[满滿]|>=|[≥≧])|"
    "(小[于於]等[于於]|(?:小[于於]|低[于於]|少[于於])或等[于於]|等[于於]或(?:小[于於]|低[于於]|少[于於])|不[大高多][于於]|不超[出过過]|(?:至多|最多)(?:能|只?可(?:以)?)?(?:持有|[拥擁]?有|收集|[获獲]得|[携攜][带帶]|使用)?|<=|[≤≦])|"
    "(未[达達]到?|[未不][满滿満]|不到|不足|[少低小][于於]|<)|"
    "([高大多][于於]|超[过過]|>)|"
    "(ちょうど|丁度|ぴったり|(?:恰好|刚好|剛好|正好|恰巧)(?:[为為是])?|等[于於]|==)|"
    "(不等[于於]|!=|≠)"
    ")$"
)
_AFTER = re.compile(
    _UNIT + " *(?:"
    "((?:或|及|か|和)?以上|起步|を下回ら(?:ない|ず))|"
    "((?:或|及|か|和)?(?:以下|以內|以内)|を超え(?:ない|ず|ません))|"
    "(未[満满滿]|を下回|に満たな)|"
    "(を[超越]え|を上回|超(?!过|過))|"
    "(ちょうど|丁度|ぴったり)|"
    "(ではない|でない)"
    ")"
)
_JOIN = re.compile(_UNIT + " *((?:~|〜|至|到|から|[-–—]|:|比))")
_CLEAN = re.compile(r"[, \t]")
RULE_ERROR = "译文改变了数值条件，请核对含等号的上下限、比例、区间、正负号或百分比"
RULE_HINT = "以上->至少 #包含边界，以下含等号，未満不含等号，请保留数字、比例、区间、正负号和百分比"


class RuleMismatch(ValueError):
    """A model reply contradicts a numeric condition in a visible line."""


def _relation(match):
    return _OPS[match.lastindex - 1] if match else None


def _constraints(line):
    """Keep operands as strings, and bind both ends of a range in their original order."""
    text = line.translate(_NARROW).replace("\t", " ")
    rules, numbers, sensitive = [], [], []
    prev, end = "", 0
    for m in _QTY.finditer(text):
        i = m.start()
        gap = text[max(end, i-24):i].strip()
        link = prev and i-end <= 24 and _JOIN.fullmatch(gap)
        sign = gap[-1] if not link and gap.endswith(("-", "+")) else ""
        first = _relation(_BEFORE.search(gap[:len(gap)-len(sign)].rstrip()))
        end = m.end()
        last = _relation(_AFTER.match(text[end:end+24].lstrip()))
        value = sign + _CLEAN.sub("", m[0])
        numbers.append(value)
        if link:
            rules.append(("ratio" if link[1] in ":比" else "range", prev, value))
        if first:
            rules.append((first, value))
        if last and last != first:
            rules.append((last, value))
        if value.endswith("%") or sign:
            sensitive.append(value)
        prev = value
    return sorted(rules), sorted(numbers), sorted(sensitive)


def check_rules(source, target):
    if source == target or not _DIGIT.search(source):
        return
    check_displayed_rules(visible(source), visible(target))


def check_displayed_rules(left, right):
    """Compare already parsed text without repeatedly tokenizing the same row."""
    rows = None
    for i, line in enumerate(BREAK.split(left)):
        if not _DIGIT.search(line):
            continue
        if rows is None:
            rows = BREAK.split(right)
        rules, values, signed = _constraints(line)
        found, actual, changed = _constraints(rows[i] if i < len(rows) else "")
        # Ordinary prose may spell out a number. Compare digits directly when
        # aligned, and always require explicit bounds, ratios, percentages and signs.
        if ((rules and found != rules) or (signed and signed != changed) or
                len(values) == len(actual) and values != actual):
            raise RuleMismatch(RULE_ERROR)
