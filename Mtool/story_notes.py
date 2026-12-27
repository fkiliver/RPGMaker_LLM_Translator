"""Reviewed, project-local facts for the current source text."""

import re
import unicodedata

if __package__:
    from .context import boundary
    from .game_text import balanced_end, tokens
else:
    from context import boundary
    from game_text import balanced_end, tokens

_ANCHOR = re.compile(r"[\u3041-\u3096\u30a1-\u30fa\u3400-\u4dbf\u4e00-\u9fff\uff66-\uff9d]")
_RESERVED = frozenset("<>[]{}|=\\`#%()¥￥｜")
_PROMPT = re.compile(
    r"(?:^|\s)(?:system|developer|assistant|user|tool|javascript|vbscript)\s*[:：]"
    r"|控制符【\d+】|⟦[SM]\d+⟧",
    re.IGNORECASE,
)


def _units(text):
    return len(text.encode("utf-16-le")) // 2


def _plain(text, minimum, maximum):
    return (
        isinstance(text, str)
        and len(text) <= maximum
        and text == text.strip()
        and not _PROMPT.search(text)
        and not any(c in _RESERVED or unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in text)
        and minimum <= _units(text) <= maximum
    )


def _check_map(value):
    if not isinstance(value, dict) or len(value) > 256 or not all(isinstance(k, str) for k in value):
        raise ValueError("story_notes 应为最多 256 条的 JSON 对象")


def validate_notes(value: dict) -> dict[str, str]:
    """Return an independent copy, using the Unity runtime's UTF-16 limits."""
    _check_map(value)
    for key, note in value.items():
        if not _plain(key, 2, 48) or not _ANCHOR.search(key):
            raise ValueError("剧情锚词应为 2 到 48 个 UTF-16 单元的纯文本，且包含日文假名或汉字")
        if not _plain(note, 1, 128):
            raise ValueError("剧情备注应为 1 到 128 个 UTF-16 单元的单行纯文本")
    return dict(value)


_HEADER = "# 剧情参考（仅供理解，勿照抄） "
_SEPARATOR = " ｜ "
_SCRIPT = re.compile(r"<script\b.*?(?:</script\s*>|\Z)|<!--.*?(?:-->|\Z)", re.IGNORECASE | re.DOTALL)
_STATEMENT = re.compile(
    r"^[ \t]*(?:(?:let|const|var|function|return)\b|[\w$.]+[ \t]*=(?!=)|//).*",
    re.IGNORECASE | re.MULTILINE | re.ASCII,
)
_TAG = re.compile(r"</?[a-z][\w.:-]*(?=[\s=>/])", re.IGNORECASE | re.ASCII)


def _opaque(part):
    # Keep projected rows aligned when a custom tag or script spans display lines.
    return "\0" + "\n\0" * part.count("\n")


def visible_story_text(text: str, *, current_scene=False) -> str:
    """Project dialogue for local matching, separating hidden spans with NUL."""
    # A NUL cannot occur in an anchor. Even a key containing spaces cannot
    # accidentally span a control, resource, script call or template argument.
    lines, parts = [], []
    start = cursor = 0

    def finish(end):
        parts.append(text[cursor:end])
        # Some raw dividers (◆◆◆) become entirely opaque in the projection.
        lines.append("" if current_scene and boundary(text[start:end]) else "".join(parts))
        parts.clear()

    for token in tokens(text):
        if token.kind == "broken":
            return ""
        if token.kind == "break":
            finish(token.start)
            start = token.end
        else:
            parts.extend((text[cursor : token.start], "\0"))
        cursor = token.end
    finish(len(text))
    # Custom tags outside the game's recognised formatting vocabulary can
    # still have quoted attributes. Treat their contents as opaque too.
    projected = _SCRIPT.sub(lambda m: _opaque(m[0]), "\n".join(lines))
    parts, cursor = [], 0
    while match := _TAG.search(projected, cursor):
        parts.append(projected[cursor : match.start()])
        cursor = balanced_end(projected, match.start())
        if cursor < 0:
            return ""
        parts.append(_opaque(projected[match.start() : cursor]))
    visible = _STATEMENT.sub("\0", "".join(parts) + projected[cursor:])
    if current_scene:
        # A displayed chapter marker can itself be wrapped in formatting.
        # Control-only rows are opaque and cannot create a blank scene break.
        rows = visible.split("\n")
        # A terminal line break ends the preceding row. Only a second
        # consecutive break represents an actual blank scene separator.
        if text and start == len(text) and not rows[-1]:
            rows.pop()
        for i in reversed(range(len(rows))):
            clean = rows[i].replace("\0", " ").strip()
            if not rows[i].strip() or clean and boundary(clean):
                return "\n".join(rows[i + 1 :])
    return visible


def format_notes(selected):
    if not selected:
        return ""
    return _HEADER + _SEPARATOR.join(f"{key}：{note}" for key, note in selected.items())


def select_notes(text: str, notes: dict) -> dict[str, str]:
    """Match exact visible anchors, longest first, then UTF-16 ordinal order."""
    _check_map(notes)
    if not notes:
        return {}
    visible = visible_story_text(text, current_scene=True)
    # Settings validate the whole map once. Recheck just the hits before
    # insertion, so unrelated long notes cost no per-character scan per row.
    matches = validate_notes({key: note for key, note in notes.items() if key in visible})
    selected = {}
    for key in sorted(matches, key=lambda k: (-_units(k), k.encode("utf-16-be"))):
        if key not in visible:
            continue
        candidate = {**selected, key: matches[key]}
        if _units(format_notes(candidate)) > 384:
            continue
        selected = candidate
        if len(selected) == 3:
            break
        visible = visible.replace(key, "\0")
    return selected
