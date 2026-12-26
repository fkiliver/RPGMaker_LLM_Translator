"""A history contains only completed, well-formed lines of prose, in source order."""

from collections import OrderedDict
import re

if __package__:
    from .game_text import BREAK, JAPANESE, tokens
else:
    from game_text import BREAK, JAPANESE, tokens

_SCENE = re.compile(
    r"^(?:[#@](?:scene|map|event|chapter)\b|\[(?:scene|map|event|chapter)\b|"
    r"(?:第[0-9０-９一二三四五六七八九十百]+[章幕話節]|序章|終章|プロローグ|エピローグ)(?:$|[\s:：・　])|"
    r"[-=─━—*＊◆◇■□※]{3,}$)", re.I)
_DIALOGUE = re.compile(r"[「『“]|[。！？!?…」』”]$|^[^:：\n]{1,16}[:：].+")
_INVALID = re.compile(r"</?think>|\0|控制符【\d+】|⟦[SM]\d+⟧", re.I)


def boundary(text):
    """Only a boundary at the start of a record permits a new worker lane."""
    first = BREAK.split(text, maxsplit=1)[0]
    return not first.strip() or bool(_SCENE.match(first.strip())) or "\f" in first


def _project(text, reference=()):
    """Extract logical lines and their ordered controls in one pass over the complete record.

    A newline or chapter title inside a script must not affect the surrounding conversation.
    A real empty line is a scene boundary, but a control-only line (e.g. an image) is not.
    """
    rows, shape, parts = [], [], []
    start = cursor = 0
    valid = not _INVALID.search(text)

    def finish(end):
        visible = "".join(parts)
        clean = visible.strip()
        raw = text[start:end].strip()
        scene = not raw or "\f" in visible or bool(_SCENE.match(raw) or _SCENE.match(clean))
        rows.append((clean, scene))
        parts.clear()

    for token in tokens(text, reference):
        parts.append(text[cursor:token.start])
        if token.kind == "break":
            finish(token.start)
            shape.append("\n")
            start = token.end
        else:
            shape.append(text[token.start:token.end])
            parts.append(" ")
            if token.kind == "broken":
                valid = False
        cursor = token.end
    parts.append(text[cursor:])
    finish(len(text))
    return rows, shape if valid else None


def _story(line):
    return bool(JAPANESE.search(line) and
                (_DIALOGUE.search(line) or (len(line) >= 10 and re.search(r"[ぁ-ゖ]", line))))


def story(text):
    for line, scene in _project(text)[0]:
        if scene:
            break
        if _story(line):
            return True
    return False


class Window:
    """Bound both unique pairs and characters. Never split a name or a dialogue turn."""
    def __init__(self, size, mode="all", chars=1024):
        self.smart = mode == "smart"
        self.size = size
        self.chars = chars
        self._pairs = OrderedDict()

    @property
    def entries(self):
        return self._pairs.items()

    @classmethod
    def from_config(cls, config, history=()):
        window = cls(config["context_size"], config["context_mode"], config["context_chars"])
        if window.size:
            for source, target in history:
                window.add(source, target)
        return window

    def copy(self):
        window = Window(self.size, "smart" if self.smart else "all", self.chars)
        window._pairs = self._pairs.copy()
        return window

    def add(self, source, target):
        if not self.size:
            return
        complete = isinstance(target, str) and bool(target.strip()) and source != target
        if not complete and not self.smart:
            return
        src, shape = _project(source)
        complete = complete and shape is not None
        if complete:
            reference = [s for s in shape if s != "\n"] if "`" in source else ()
            dst, other = _project(target, reference)
            complete = shape == other and all(bool(a) == bool(b) for (a, _), (b, _) in zip(src, dst))

        for i, (a, scene) in enumerate(src):
            # Even a skipped or failed record can contain the start of a new scene.
            if self.smart and scene:
                self._pairs.clear()
                continue
            if not complete or not JAPANESE.search(a) or self.smart and not _story(a):
                continue
            b = dst[i][0]
            if a == b or len(a) + len(b) > self.chars:
                continue
            self._pairs[a] = b
            self._pairs.move_to_end(a)
            if len(self._pairs) > self.size:
                self._pairs.popitem(last=False)

    def for_text(self, text):
        if not self._pairs:
            return ()
        current = set()
        for line, scene in _project(text)[0]:
            if self.smart and scene:
                break
            if not self.smart or _story(line):
                current.add(line)
        if not current:
            return ()
        selected, used = [], 0
        for a, b in reversed(self.entries):
            if a in current:
                continue
            if used + len(a) + len(b) > self.chars:
                break
            selected.append((a, b))
            used += len(a) + len(b)
        return tuple(reversed(selected))
