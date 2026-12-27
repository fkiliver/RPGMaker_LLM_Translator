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
_SPEAKER = re.compile(r"[\\\x1b¥￥](?:N|Name)<[^<>\r\n]{1,64}>", re.I)
# A masked object may leave を at the beginning, or after an internal gap.
# Other particles can start normal words such as とても and がんばって.
_MISSING_ARGUMENT = re.compile(r"(?:^|\s)を|[「『、，,]\s+[がにへと](?=[\u4e00-\u9fffァ-ヺ])")
_MENU = re.compile(r"(?:(?:(?:ゲーム|データ)を)?(?:セーブ|ロード|終了|上書き)しますか|"
                   r"タイトル(?:画面)?に戻りますか)[?？]?")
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
    speaker = False
    valid = not _INVALID.search(text)

    def finish(end):
        visible = "".join(parts)
        clean = visible.strip()
        raw = text[start:end].strip()
        scene = not raw or "\f" in visible or bool(_SCENE.match(raw) or _SCENE.match(clean))
        rows.append((clean, scene, speaker))
        parts.clear()

    for token in tokens(text, reference):
        parts.append(text[cursor:token.start])
        if token.kind == "break":
            finish(token.start)
            shape.append("\n")
            start = token.end
            speaker = False
        else:
            value = text[token.start:token.end]
            if not speaker and _SPEAKER.fullmatch(value) and not "".join(parts).strip():
                speaker = True
            shape.append(value)
            parts.append(" ")
            if token.kind == "broken":
                valid = False
        cursor = token.end
    parts.append(text[cursor:])
    finish(len(text))
    return rows, shape if valid else None


def _story(line, speaker):
    if not JAPANESE.search(line):
        return False
    # A name box marks even a two-character reply as dialogue. Only the presence
    # of the tag matters, so no game parameter reaches a later model request.
    if speaker:
        return True
    if _MENU.fullmatch(line):
        return False
    return bool(_DIALOGUE.search(line) or re.match(r"^【[^】]{1,24}】\s*\S", line) or
                (len(line) >= 10 or line.endswith("、")) and re.search(r"[ぁ-ゖ]", line))


def story(text):
    for line, scene, speaker in _project(text)[0]:
        if scene:
            break
        if _story(line, speaker):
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
    def from_config(cls, config, history=(), *, selected=False):
        window = cls(config["context_size"], config["context_mode"], config["context_chars"])
        if window.size:
            for source, target in history:
                window.add(source, target, selected=selected)
        return window

    def copy(self):
        window = Window(self.size, "smart" if self.smart else "all", self.chars)
        window._pairs = self._pairs.copy()
        return window

    def add(self, source, target, *, selected=False):
        if not self.size:
            return
        complete = isinstance(target, str) and bool(target.strip()) and source != target
        if not complete and not self.smart:
            return
        src, shape = _project(source)
        complete = complete and shape is not None
        if complete:
            reference = [s for s in shape if s != "\n"]
            dst, other = _project(target, reference)
            complete = shape == other and all(bool(a[0]) == bool(b[0]) for a, b in zip(src, dst))

        # The workbench preview already removed markup, including speaker labels.
        # A selected plain pair still has to pass all shape, scene and budget checks.
        approved = selected and shape == [] and len(src) == 1
        for i, (a, scene, speaker) in enumerate(src):
            # Even a skipped or failed record can contain the start of a new scene.
            if self.smart and scene:
                self._pairs.clear()
                continue
            if not complete or not JAPANESE.search(a) or self.smart and not approved and not _story(a, speaker):
                continue
            # Removing an inline call can leave a bare case particle after a pause.
            # Translate the line normally, but don't teach this fragment to the next turn.
            if self.smart and shape and _MISSING_ARGUMENT.search(a):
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
        for line, scene, speaker in _project(text)[0]:
            if self.smart and scene:
                break
            if not self.smart or _story(line, speaker):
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
