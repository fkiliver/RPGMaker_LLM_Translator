"""Read game markup as data. No scripts or escape sequences are evaluated."""

from dataclasses import dataclass
import re

JAPANESE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff66-\uff9f]")
RESOURCE = re.compile(
    r"(?:^|[/\\])(?:audio|img|movies|fonts|pictures|bgm|bgs|se|me)[/\\]"
    r"|\.(?:(?![0-9]{3}$)[a-z0-9]{3}|jpeg|webp|webm|rpgmvp|rpgmvo|rpgmvm|ogg_|png_|m4a_|json|asset|prefab|unity|bundle)$",
    re.I | re.ASCII,
)
BREAK = re.compile(r"\r\n?|\n")
MARKER = re.compile(r"控制符【[0-9]+】")
_ATOM = re.compile(
    r"控制符【\d+】|⟦[SM]\d+⟧|\{\{[\w.:-]+\}\}|ZM[A-Z]Z|\{\{|\}\}"
    r"|\{\w+(?:[ ]*,[ ]*-?\d+)?[ ]*(?::[^{}\r\n]+)?\}"
    r"|%%|%(?:\d+\$)?[-+0]?\d*(?:\.\d+)?[sSdDifFuxX]|%\d+",
    re.ASCII,
)
_ESCAPE = re.compile(r"[\\\x1b¥￥](?:[A-Za-z_][A-Za-z_0-9]*|[{}\\$.|<>^!`])")
_CALL = re.compile(r"\$?[A-Za-z_]\w*(?:\??\.[A-Za-z_$][\w$]*)*(?=(?:\?\.)?[\[(]|`)", re.ASCII)
_LOCAL = r"\u3041-\u3096\u30a1-\u30fa\u30fc\u3400-\u4dbf\u4e00-\u9fff\uff66-\uff9f"
_LOCAL_START = re.compile(f"[{_LOCAL}]")
# Require quotes or a numeric call followed by a member, not a menu annotation
# such as 装備(武器). Unquoted Japanese members must continue the chain.
_INDEX_KEY = re.compile(r"""[ \t]*['"\x60]""")
_LOCAL_CALL = re.compile(
    rf"(?:[A-Za-z_$][A-Za-z0-9_$]*\??\.)*[{_LOCAL}][{_LOCAL}0-9_]{{0,31}}"
    rf"(?:\??\.[{_LOCAL}A-Za-z_$][{_LOCAL}A-Za-z0-9_$]{{0,31}})*"
    rf"""(?=(?:\?\.)?(?:[\[(][ \t]*['"\x60]|\([ \t]*[0-9]+[ \t]*\)\??\.[{_LOCAL}A-Za-z_$]))""")
_MEMBER = re.compile(
    rf"\??\.(?:[A-Za-z_$][A-Za-z0-9_$]*|[{_LOCAL}][{_LOCAL}0-9_]{{0,31}}(?=\??\.|[\[(]))")
_TAG = re.compile(
    r"</?(?:b|i|s|u|br|color|size|font|style|link|sprite|mark|pos|alpha|align|material|voffset|space|nobr|"
    r"noparse|sub|sup|quad|indent|cspace|mspace|line-height|rotate|width|margin|gradient|ruby|rt|a|allcaps|uppercase|lowercase|smallcaps|strikethrough|font-weight|line-indent|margin-left|margin-right|page)(?=[\s=>/])"
    r"|<#[0-9a-f]{3,8}>", re.I | re.ASCII)
# Mod attributes and script bodies are data too. Leave bare unknown labels
# (e.g. <pageant>) and Translator++'s <SG...:text> fields to their callers.
_MOD_TAG = re.compile(r"<(?!SG)[A-Za-z][\w:.-]*(?:\s+[\w:.-]+)*\s*=|</[A-Za-z][\w:.-]*\s*>")
_SCRIPT = re.compile(r"<script(?=[\s>/])", re.IGNORECASE | re.ASCII)
_SCRIPT_END = re.compile(r"</script\s*>", re.IGNORECASE | re.ASCII)
# An equals sign alone also occurs in displayed stats (e.g. HP=残り).
_STATEMENT = re.compile(
    r"[ \t]*(?://|(?:let|const|var)[ \t]+[\w$]+[ \t]*=(?!=)"
    r"|[A-Za-z_$][\w$]*(?:\??\.[\w$]+)+[ \t]*=(?!=)"
    r"|[A-Za-z_$][\w$]*[ \t]*=[ \t]*['\"\x60]"
    rf"|(?:[a-z_$][\w$]*\??\.){{2,}}[{_LOCAL}][{_LOCAL}0-9_]*;?[ \t]*$)", re.ASCII)
_SYMBOL = re.compile(r"[♡♥❤⭐💕💗💖💘💝💞💓♪♫♬★☆✦✧◆◇※♂♀↑↓→←↔◎●○■□▶▼▲△▽]"
                     r"[\ufe0e\ufe0f]?")
_PAIRS = {"(":")", "[":"]", "{":"}", "<":">"}
_QUOTES = "'\"`"
_DIALOGUE = {"「": "」", "『": "』"}
_QUOTE_MARKS = re.compile('[「」『』“”"]')
_CODE = re.compile(r"^\s*(?:[$a-z_][\w.$?]*\s*\(|(?:let|const|var|return|function)\b|\([^()]*\)\s*=>|[\w$]+\s*=>)", re.I | re.ASCII)


@dataclass(frozen=True, slots=True)
class Token:
    start: int
    end: int
    kind: str


def balanced_end(text, start):
    """Resolve brackets and quoted arguments, including nested `...${...}` templates."""
    opener = text[start]
    stack = [_PAIRS.get(opener, opener)]
    i = start + 1
    while i < len(text):
        c, top = text[i], stack[-1]
        i += 1
        if c == "\\" and (top in _QUOTES or (i < len(text) and text[i] in _QUOTES + "\\{}[]()<>")):
            i += 1
        elif c == top:
            stack.pop()
            if not stack:
                return i
        elif top in _QUOTES:
            if top == "`" and c == "$" and text.startswith("{", i):
                stack.append("}")
                i += 1
        elif c in _QUOTES:
            stack.append(c)
        elif c in "([{":
            stack.append(_PAIRS[c])
        elif c in ")]}" and top != ">":
            return -1
        elif c == "/" and top != ">" and text.startswith("*", i):
            close = text.find("*/", i+1)
            if close < 0:
                return -1
            i = close + 2
        elif c == "/" and top != ">" and text.startswith("/", i):
            close = BREAK.search(text, i+1)
            if not close:
                return -1
            i = close.end()
    return -1


def _call_start(text, i):
    c = text[i]
    if c == "$":
        return True
    if i and text[i-1].isascii() and (text[i-1].isalnum() or text[i-1] in "_$."):
        return False
    if c.isascii():
        return c.isalpha() or c == "_"
    return _LOCAL_START.match(c) and (not i or not _LOCAL_START.match(text[i-1]))


def _call_end(text, start, template_close):
    # A closing display backtick is not a tagged template argument.
    m = _CALL.match(text, start) or _LOCAL_CALL.match(text, start)
    if not m or m.end() == template_close:
        return start
    i = m.end()
    if text[i] == "[" and text[start] != "$" and not _INDEX_KEY.match(text, i + 1):
        return start  # Ordinary menu label such as HP[回復].
    while i < len(text):
        if i == template_close:
            break
        if text.startswith(("?.(", "?.["), i):
            i += 2
        if text[i] in "([`":
            i = balanced_end(text, i)
            if i < 0:
                return -1
        elif m := _MEMBER.match(text, i):
            i = m.end()
        else:
            break
    return i


def tokens(text, reference=()):
    """Optional source signature disambiguates Latin-only translated display templates."""
    i, n, template_close, call_end = 0, len(text), -1, -1
    index = 0
    while i < n:
        start, c, kind = i, text[i], "control"
        if i == 0 or text[i-1] in "\r\n":
            line_end = BREAK.search(text, i)
            limit = line_end.start() if line_end else n
            if limit > i and RESOURCE.search(text[i:limit].strip()):
                yield Token(i, limit, "resource")
                index += 1
                i = limit
                continue
            if i > template_close and _STATEMENT.match(text, i, limit):
                yield Token(i, limit, "literal")
                index += 1
                i = limit
                continue
        if c in "\r\n":
            i = BREAK.match(text, i).end()
            kind = "break"
        elif c == "`":
            kind = "literal"
            if i == template_close:
                i += 1
            elif text.startswith("```", i):
                close = text.find("```", i+3)
                i = close + 3 if close >= 0 else -1
            else:
                close = balanced_end(text, i)
                if close < 0:
                    i = -1
                elif ((index < len(reference) and reference[index] == "`" or JAPANESE.search(text, i+1, close-1))
                      and not _CODE.match(text[i+1:close-1]) and not _STATEMENT.match(text, i+1, close-1)):
                    # The delimiters are immutable, the display text between them is translatable.
                    template_close = close-1
                    i += 1
                else:
                    i = close
        elif c in "$#%" and text.startswith("{", i+1):
            i = balanced_end(text, i+1)
            kind = "literal"
        elif c in "\\\x1b¥￥" and (m := _ESCAPE.match(text, i)):
            i = m.end()
            if text[i-1] == "$" and text.startswith("{", i):
                i = balanced_end(text, i)
                kind = "literal"
            elif i < n and text[i] in "[<(" and text[i-1].isalnum():
                end = balanced_end(text, i)
                if end < 0 or any(x in text[i+1:end-1] for x in ("\\","[","(","`","$",'"',"'")):
                    kind = "literal"
                i = end
            elif text[start:i].endswith("`"):
                kind = "literal"
        elif c == "<" and text.startswith("<!--", i):
            close = text.find("-->", i+4)
            i = close + 3 if close >= 0 else -1
            kind = "literal"
        elif c == "<" and _SCRIPT.match(text, i):
            i = balanced_end(text, i)
            if i > start and not text[start:i-1].rstrip().endswith("/"):
                close = _SCRIPT_END.search(text, i)
                i = close.end() if close else -1
            kind = "literal"
        elif c == "<" and _TAG.match(text, i):
            i = balanced_end(text, i)
            if i > start and any(x in text[start:i] for x in ("`","${","\\","'","\"")):
                kind = "literal"
        elif c == "<" and _MOD_TAG.match(text, i):
            i = balanced_end(text, i)
            kind = "literal"
        elif c in "{}%控⟦Z" and (m := _ATOM.match(text, i)):
            i = m.end()
            if c in "控⟦":
                kind = "literal"
        elif _call_start(text, i) and (end := _call_end(text, i, template_close)) != i:
            # In two adjacent calls the conjunction is prose: get()と音声("星").
            if i == call_end and end > i + 1 and c in "とや" and _LOCAL_START.match(text[i+1]):
                start += 1
            call_end = end
            # Restored functions can abut translated prose, e.g. 听音声("星").
            # Prefer only an exact original function after an unmarked CJK prefix.
            if end > i and index < len(reference) and _LOCAL_START.match(reference[index]):
                expected = reference[index]
                at = end - len(expected)
                if at > i and text.startswith(expected, at) and all(_LOCAL_START.match(ch) for ch in text[i:at]):
                    start = at
            i = end
            kind = "literal"
        elif (m := _SYMBOL.match(text, i)):
            i = m.end()
            kind = "literal"
        else:
            i += 1
            continue
        if i < 0:
            yield Token(start, n, "broken")
            return
        yield Token(start, i, kind)
        if kind != "break":
            index += 1


def visible(text, transform=lambda s: s, *, reference=(), spans=None):
    """Replace non-prose with a separator, retaining the original line boundaries."""
    output, prev = [], 0
    for token in tokens(text, reference) if spans is None else spans:
        output.append(transform(text[prev:token.start]))
        part = text[token.start:token.end]
        output.append(part if token.kind == "break" else " " + "".join(BREAK.findall(part)))
        prev = token.end
    output.append(transform(text[prev:]))
    return "".join(output)


def signature(text):
    return [text[t.start:t.end] for t in tokens(text) if t.kind != "break"]


def restore_quotes(source, target):
    """Restore one outer dialogue pair on masked text. Leave nested and split dialogue alone."""
    line = source.strip()
    if not line or line[0] not in _DIALOGUE or line[-1] != _DIALOGUE[line[0]] or BREAK.search(line):
        return target
    value = target.strip()
    if not value or BREAK.search(value) or _QUOTE_MARKS.search(line[1:-1]):
        return target
    left = value[0] in '「『“"'
    right = value[-1] in '」』”"'
    if not (left or right) or left and right and value[0] == line[0] and value[-1] == line[-1]:
        return target
    inner = value[int(left):len(value) - int(right)]
    if not inner.strip() or _QUOTE_MARKS.search(inner):
        return target
    start = len(target) - len(target.lstrip())
    return target[:start] + line[0] + inner + line[-1] + target[start+len(value):]


def layout(text, reference=(), *, spans=None):
    # Scan the full record. A quote or template may span multiple physical lines.
    rows = [(bool(row.strip()), []) for row in BREAK.split(text)]
    index = 0
    for token in tokens(text, reference) if spans is None else spans:
        value = text[token.start:token.end]
        if token.kind != "break":
            rows[index][1].append(value)
        index += len(BREAK.findall(value))
    return tuple(rows)


def needs_translation(text, *, spans=None):
    # Broken expressions containing Japanese need an explicit row error instead of silent success.
    if not JAPANESE.search(text):
        return False
    if not BREAK.search(text) and RESOURCE.search(text.strip()):
        return False
    plain = visible(text, spans=spans)
    return any(JAPANESE.search(row) and not RESOURCE.search(src.strip())
               for row, src in zip(BREAK.split(plain), BREAK.split(text))) or any(
                   t.kind == "broken" for t in (tokens(text) if spans is None else spans))
