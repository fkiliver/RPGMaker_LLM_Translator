"""Find literal game names without treating a formatting change as a word break."""

import re
import unicodedata

from Mtool.game_text import tokens
from Mtool.glossary import word
from Mtool.story_notes import visible_story_text

_STYLE = re.compile(
    r"[\\\x1b¥￥](?:(?:c|fs|oc|ow)\[\d+\]|[{}.!|<>^])|<#[0-9a-f]{3,8}>|"
    r"</?(?:b|i|s|u|color|size|font|style|mark|alpha|material|gradient|link|sub|sup|"
    r"uppercase|lowercase|smallcaps|strikethrough|font-weight)(?:[\s=][^<>]*)?>",
    re.IGNORECASE,
)
_HAN = re.compile(r"[々〆\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U000323af]")
_KATAKANA = re.compile(r"[ァ-ヺーｦ-ﾟ]")
_TITLE = re.compile(r"(?:様|君|氏|殿|先生|先輩)(?![々〆\u3400-\u4dbf\u4e00-\u9fff])")


def project(raw):
    """Use a tab for zero-width styles and a newline for opaque spans and real breaks.

    Neither can appear in a literal name. Preserve tokens inside other commands
    as opaque by only marking styles recognized at the top level of the parser.
    """
    # Do not rewrite whitespace until the parser has recognized quoted
    # arguments such as 音声(\t"ミカ"). Reserve one internal marker for styles.
    if "\x01" in raw:
        return ""
    text = raw
    if _STYLE.search(text):
        parts, cursor = [], 0
        for span in tokens(text):
            if span.kind == "broken":
                return ""
            if _STYLE.fullmatch(text[span.start : span.end]):
                parts.extend((text[cursor : span.start], "\x01"))
                cursor = span.end
        text = "".join(parts) + text[cursor:]
    return re.sub(r"[\0\t\r\n]+", "\n", visible_story_text(text)).replace("\x01", "\t").strip()


def _connected(edge, adjacent, beyond):
    return bool(
        (word(unicodedata.normalize("NFKC", edge)) and word(unicodedata.normalize("NFKC", adjacent)))
        or (
            _KATAKANA.fullmatch(edge)
            and _KATAKANA.fullmatch(beyond if adjacent in {"・", "･", "·"} else adjacent)
        )
        or (_HAN.fullmatch(edge) and _HAN.fullmatch(adjacent))
    )


def locate(name, text, glossary=None):
    """Return (first valid offset, any embedded occurrence) in a projected string.

    Search the unjoined text. Only inspect neighbors in the rendered spelling,
    so ミ\\C[2]カ is not invented as a literal key and ミカ\\C[0]ン is one word.
    """
    at = text.find(name)
    if at < 0 or not name:
        return -1, False
    visible = text.replace("\t", "")
    spans = (
        [(a, b) for a, b, _ in glossary.matches(visible, spans=()) if b - a > len(name)]
        if glossary and glossary.entries
        else ()
    )
    first, embedded, skipped, cursor = -1, False, 0, 0
    while at >= 0:
        skipped += text.count("\t", cursor, at)
        start = at - skipped
        end = start + len(name)
        left = visible[start - 1] if start else ""
        right = visible[end : end + 1]
        if (
            _connected(name[0], left, visible[start - 2] if start >= 2 else "")
            or (_connected(name[-1], right, visible[end + 1 : end + 2]) and not _TITLE.match(visible, end))
            or any(a <= start and end <= b for a, b in spans)
        ):
            embedded = True
        elif first < 0:
            first = at
        if first >= 0 and embedded:
            break
        cursor, at = at, text.find(name, at + 1)
    return first, embedded
