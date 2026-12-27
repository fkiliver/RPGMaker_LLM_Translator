"""Non-destructive highlighting of game markup in the two native text panes."""

from collections import Counter

from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import QTextEdit

from Mtool.game_text import tokens

MARK = ("#4b3bb8", "#eae7ff")
MISSING = ("#944816", "#ffedd2")
INVALID = ("#a13148", "#ffdee6")
TERM = ("#096957", "#d9f5ec")


def _selections(widget, text, bounds):
    """Tokenizer offsets are Python codepoints. Qt positions count UTF-16 units."""
    selections = []
    cursor = QTextCursor(widget.document())
    previous = position = 0
    for start, end, colors in sorted(bounds):
        if start < previous or start >= end:
            continue
        position += len(text[previous:start].encode("utf-16-le")) // 2
        cursor.setPosition(position)
        position += len(text[start:end].encode("utf-16-le")) // 2
        cursor.setPosition(position, QTextCursor.KeepAnchor)
        previous = end
        selection = QTextEdit.ExtraSelection()
        selection.cursor = QTextCursor(cursor)
        selection.format.setForeground(QColor(colors[0]))
        selection.format.setBackground(QColor(colors[1]))
        selections.append(selection)
        if len(selections) == 512:
            break
    widget.setExtraSelections(selections)


def annotate(source, target, glossary):
    """Color original and translated spans without changing text or the undo stack."""
    left, right = source.toPlainText(), target.toPlainText()
    spans = list(tokens(left))
    reference = [left[t.start : t.end] for t in spans if t.kind != "break"]
    original = Counter(reference)
    seen = Counter()
    translated = []
    for t in tokens(right, reference):
        if t.kind == "break":
            continue
        value = right[t.start : t.end]
        seen[value] += 1
        invalid = t.kind == "broken" or seen[value] > original[value]
        translated.append((t.start, t.end, INVALID if invalid else MARK))
    pieces, colors = [], []
    for t in spans:
        if t.kind == "break":
            continue
        value = left[t.start : t.end]
        absent = seen[value] == 0
        if not absent:
            seen[value] -= 1
        shade = INVALID if t.kind == "broken" else MISSING if absent else MARK
        colors.append((t.start, t.end, shade))
        if t.kind in ("control", "literal"):
            pieces.append((value, absent))
    matches = list(glossary.matches(left, spans))
    colors.extend((start, end, TERM) for start, end, _ in matches)
    _selections(source, left, colors)
    _selections(target, right, translated)
    return pieces, [t.src + " → " + t.dst for _, _, t in matches]
