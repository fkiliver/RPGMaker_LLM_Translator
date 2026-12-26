"""A history contains only completed, well-formed lines of prose, in source order."""

from collections import deque
import re

if __package__:
    from .game_text import BREAK, JAPANESE, MARKER, tokens, visible, layout
else:
    from game_text import BREAK, JAPANESE, MARKER, tokens, visible, layout

_SCENE = re.compile(
    r"^(?:[#@](?:scene|map|event|chapter)\b|\[(?:scene|map|event|chapter)\b|"
    r"(?:第[0-9０-９一二三四五六七八九十百]+[章幕話節]|序章|終章|プロローグ|エピローグ)(?:$|[\s:：・　])|"
    r"[-=─━—*＊◆◇■□※]{3,}$)", re.I)
_DIALOGUE = re.compile(r"[「『“]|[。！？!?…」』”]$|^[^:：\n]{1,16}[:：].+")
_INVALID = re.compile(r"</?think>|\0|控制符【\d+】|⟦[SM]\d+⟧", re.I)


def boundary(text):
    return not text.strip() or bool(_SCENE.match(text.strip())) or "\f" in text


def story(text):
    if boundary(text):
        return False
    line = visible(text).strip()
    return bool(line and JAPANESE.search(line) and
                (_DIALOGUE.search(line) or (len(line) >= 10 and re.search(r"[ぁ-ゖ]", line))))


def _safe_lines(source, target, smart):
    if not isinstance(target, str) or source == target or not target.strip() or _INVALID.search(target):
        return
    if layout(source) != layout(target) or any(
            t.kind == "broken" for s in (source, target) for t in tokens(s)):
        return
    src, dst = BREAK.split(visible(source)), BREAK.split(visible(target))
    if len(src) != len(dst) or any(bool(a.strip()) != bool(b.strip()) for a, b in zip(src, dst)):
        return
    for a, b in zip(src, dst):
        a, b = a.strip(), b.strip()
        if a and b and a != b and JAPANESE.search(a) and (not smart or story(a)):
            yield a, b


class Window:
    """Bound both pairs and characters. Do not slice a name or the two halves of a turn."""
    def __init__(self, size, mode="all", chars=1024):
        self.smart = mode == "smart"
        self.entries = deque(maxlen=size)
        self.chars = chars

    @classmethod
    def from_config(cls, config):
        return cls(config["context_size"], config["context_mode"], config["context_chars"])

    def add(self, source, target):
        if not self.entries.maxlen:
            return
        if self.smart and boundary(source):
            self.entries.clear()
            return
        for pair in _safe_lines(source, target, self.smart):
            if sum(map(len, pair)) > self.chars:
                continue
            if self.entries and pair == self.entries[-1]:
                continue
            self.entries.append(pair)

    def for_text(self, text):
        if not self.entries or (self.smart and not story(text)):
            return ()
        current = visible(text).strip()
        selected, used, seen = [], 0, {current}
        for a, b in reversed(self.entries):
            if a in seen:
                continue
            if used + len(a) + len(b) > self.chars:
                break
            seen.add(a)
            selected.append((a,b))
            used += len(a) + len(b)
        return tuple(reversed(selected))
