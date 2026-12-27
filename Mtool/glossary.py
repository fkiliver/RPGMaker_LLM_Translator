"""Match names in displayed text, independently of the model prompt template."""

from dataclasses import dataclass
import re
import unicodedata

if __package__:
    from .semantics import automatic_locks, check_rules, compact_locks
    from .game_text import tokens, JAPANESE, MARKER, layout, signature, restore_quotes
else:
    from semantics import automatic_locks, check_rules, compact_locks
    from game_text import tokens, JAPANESE, MARKER, layout, signature, restore_quotes

_VARIABLE = re.compile(r"[\\\x1b¥￥][Vv]\[")
_VARIANT = re.compile(r"[\uff01-\uff5e]|[\uff66-\uff9d][\uff9e\uff9f]?|.[\u3099\u309a]|.", re.S)
_INVALID = re.compile(r"[\x00\r\n]|</?think>", re.I)


def units(s):
    for part in _VARIANT.finditer(s):
        raw = part[0]
        yield part.start(), part.end(), unicodedata.normalize("NFKC", raw) if (
            len(raw) > 1 or "\uff01" <= raw <= "\uff9f") else raw


def word(c):
    return c.isascii() and (c.isalnum() or c == "_")


@dataclass(frozen=True, slots=True)
class Term:
    src: str
    dst: str
    info: str = ""
    lock: bool = False

    def line(self):
        return self.src + "->" + self.dst + (" #" + self.info if self.info else "")


class Glossary:
    """Leftmost longest match. Prefer exact spellings and skip ambiguous width aliases."""
    def __init__(self, terms=()):
        self.index = {}
        self.entries = tuple(terms)
        for term in self.entries:
            if (not term.src.strip() or not term.dst.strip() or
                    any(_INVALID.search(field) for field in (term.src, term.dst, term.info))):
                raise ValueError("术语需要非空的原文和译文，且不能含换行或思考标签")
            if term.lock and (signature(term.src) or signature(term.dst)):
                raise ValueError("锁定的专名请只填显示文字，控制符、调用和特殊符号由程序自动保护")
            node = self.index
            for _, _, piece in units(term.src):
                node = node.setdefault(piece, {})
            node.setdefault(None, {})[term.src] = term

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("dict 应为 JSON 对象")
        terms = []
        for source, value in data.items():
            if isinstance(value, str):
                value = [value]
            if (not isinstance(source, str) or not isinstance(value, list) or not 1 <= len(value) <= 3 or
                    not all(isinstance(v, str) for v in value) or (len(value) == 3 and value[2] != "lock")):
                raise ValueError('术语需填译文、[译文, 备注] 或 [译文, 备注, "lock"]')
            terms.append(Term(source, value[0], value[1] if len(value) > 1 else "", len(value) == 3))
        return cls(terms)

    def _match(self, text, offset):
        pieces = list(units(text))
        i = 0
        while i < len(pieces):
            start = pieces[i][0]
            node, found, j = self.index, None, i
            while j < len(pieces):
                node = node.get(pieces[j][2])
                if node is None:
                    break
                j += 1
                if None not in node:
                    continue
                if (i and word(pieces[i-1][2]) and word(pieces[i][2])) or (
                        j < len(pieces) and word(pieces[j-1][2]) and word(pieces[j][2])):
                    continue
                end = pieces[j-1][1]
                forms = node[None]
                term = forms.get(text[start:end]) or (next(iter(forms.values())) if len(forms) == 1 else None)
                if term:
                    found = (end, term, j)
            if found:
                end, term, i = found
                yield offset + start, offset + end, term
            else:
                i += 1

    def matches(self, text, spans=None):
        if not self.index:
            return
        start = 0
        for token in tokens(text) if spans is None else spans:
            if start < token.start:
                yield from self._match(text[start:token.start], start)
            start = token.end
        if start < len(text):
            yield from self._match(text[start:], start)

    def prompt(self, text, full=False):
        terms = self.entries if full else dict.fromkeys(term for _, _, term in self.matches(text))
        return "\n".join(term.line() for term in terms if not term.lock)


class Protection:
    """Number opaque spans per request. Resolve only a verified sequence of placeholders."""
    def __init__(self, source, glossary, *, protect_all=False, start=1, keep_markers=False,
                 protect_rules=False):
        self.source = source
        spans = list(tokens(source))
        if any(s.kind == "broken" for s in spans):
            raise ValueError("游戏文本中有未闭合的反引号、变量或调用，请先核对原文")
        # A speaker label such as \N<係員> looks like prose to the model. Mask the
        # entire record's controls, including adjacent variables, with one numbering
        # scheme. Keep the existing wire format for ordinary numeric controls.
        if not protect_all:
            protect_all = any(s.kind == "control" and JAPANESE.search(source, s.start, s.end)
                              for s in spans)
        ranges = [(s.start, s.end, source[s.start:s.end], "") for s in spans
                  if s.kind != "break" and (protect_all or s.kind != "control")]
        for a, b, term in glossary.matches(source, spans):
            if term.lock:
                ranges.append((a, b, term.dst, "专名 " + term.dst + (" " + term.info if term.info else "")))
        self.protect_rules = protect_rules
        ranges.extend(automatic_locks(source, spans, ranges, protect_rules))
        self.mapping, self.notes, self.originals = {}, {}, {}
        cursor, number, parts = 0, start, []
        reserved = set(MARKER.findall(source))
        for a, b, value, note in compact_locks(source, ranges):
            while f"控制符【{number}】" in reserved:
                number += 1
            # On a stronger retry the input is already masked. Preserve the outer plan's
            # unique IDs, including any that stand for literal marker-looking game text.
            marker = value if keep_markers and MARKER.fullmatch(value) else f"控制符【{number}】"
            self.mapping[marker] = value
            self.originals[marker] = source[a:b]
            if note:
                self.notes[marker] = note
            elif _VARIABLE.match(value):
                self.notes[marker] = "游戏变量，必须保留"
            parts.extend((source[cursor:a], marker))
            cursor = b
            number += 1
        self.next = number
        self.masked = "".join(parts) + source[cursor:]
        # Preserve a missing boundary only for a pinned name immediately followed
        # by a game variable. Never insert anything into an ordinary sentence.
        self.separators = []
        if "、" in self.masked and self.notes:
            for m in MARKER.finditer(self.masked):
                if not self.notes.get(m[0], "").startswith("专名 ") or not self.masked.startswith("、", m.end()):
                    continue
                pos = m.end() + 1
                next_id = MARKER.match(self.masked, pos)
                token = next_id[0] if next_id else self.masked[pos:pos+3]
                if _VARIABLE.match(self.mapping.get(token, token)):
                    self.separators.append((m[0], token))

    def hints(self, text):
        return [key + "->" + key + (" #" + self.notes[key] if key in self.notes else "")
                for key in MARKER.findall(text) if key in self.mapping]

    def expand(self, text):
        for name, variable in self.separators:
            text = text.replace(name + variable, name + "，" + variable, 1)
        return MARKER.sub(lambda m: self.mapping[m[0]], text)

    def expand_source(self, text):
        """Reconstruct source history without substituting the localized names."""
        return MARKER.sub(lambda m: self.originals[m[0]], text)

    def restore(self, text):
        text = restore_quotes(self.masked, text)
        if layout(self.masked) != layout(text) or MARKER.findall(text) != list(self.mapping):
            raise ValueError("控制符或行结构与原文不一致")
        check_rules(self.masked, text)
        restored = self.expand(text)
        expected = signature(self.source)
        found = list(tokens(restored, expected))
        if (expected != [restored[t.start:t.end] for t in found if t.kind != "break"] or
                any(t.kind == "broken" for t in found)):
            raise ValueError("还原游戏文本后控制符发生了变化")
        if self.protect_rules:
            check_rules(self.source, restored)
        return restored
