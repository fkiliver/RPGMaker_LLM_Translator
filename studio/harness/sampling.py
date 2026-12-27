"""Deterministic sampling of visible Japanese lines for a first terminology and story pass."""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from itertools import chain

from Mtool.context import boundary

from .story import _UNSAFE, _plain
from .types import Line

_LETTER = re.compile(r"[ぁ-ゖァ-ヺ㐀-䶿一-鿿ｦ-ﾝ]")
_PROSE = re.compile(r"[0-9０-９ぁ-ゖァ-ヺー々㐀-䶿一-鿿「」『』“”！？。!?、…・〜～ 　]+")
_LABEL = re.compile(r"^(?:【([\w・ー]{1,24})】|([\w・ー]{1,24})\s*(?=[「『“:：]))")
_NAME = re.compile(r"[^\W\d_][\w・ー -]{0,31}")
_QUOTE = re.compile(r"[「『“」』”]")
_PROPER = re.compile(r"[ァ-ヺ][ァ-ヺー・]{1,16}|[一-鿿]{1,8}(?:さん|くん|様|さま|先生|先輩)")
_DETAIL = re.compile(r"姉|兄|妹|弟|母|父|師匠|仲間|親友|幼馴染|呼んで|と申|という|王国|神殿|魔法|伝説")
_MENU = re.compile(
    r"(?:(?:メニュー|設定|オプション|システム|タイトル(?:画面)?(?:へ(?:戻る)?|に戻る)?|ニューゲーム|"
    r"はじめから|最初から|つづきから|続きから|コンティニュー|ゲーム(?:終了|開始)|"
    r"セーブ(?:データ)?|ロード|ファイル|スロット|データ|項目|選択肢|ボタン|ページ|"
    r"決定|確認|キャンセル|戻る|閉じる|終了|選択|次へ|前へ|スキップ|バックログ|"
    r"アイテム|装備|スキル|ステータス|戦う|逃げる|攻撃|防御|所持金|経験値|レベル|"
    r"(?:BGM|BGS|SE|ME|効果音|音楽|ボイス)?音量|効果音|音楽|ボイス|操作説明|画面サイズ|"
    r"全画面|ウィンドウ|自動送り|言語|既読|履歴|"
    r"保存|读取|返回|取消|退出|确定|继续游戏|开始游戏)"
    r"(?:\s*(?:(?:番号|項目|スロット|No\.?)\s*)?(?:[:・\-+]\s*)?\d+\s*(?:G|円|個|番)?)?|"
    r"(?:(?:ゲーム|データ)を)?(?:セーブ|ロード|終了|上書き)しますか|タイトル(?:画面)?に戻りますか)"
    r"[。!?…]*",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class _Row:
    position: int
    scene: int
    speaker: str
    score: int


def _candidate(position, line):
    if not _LETTER.search(line.source):
        return None
    # Plain Japanese without even a possible control opener needs no tokenization.
    # Apply the story skill's instruction filter on both paths.
    if _PROSE.fullmatch(line.source):
        text = unicodedata.normalize("NFKC", line.source.strip())
        if _UNSAFE.search(text):
            return None
    else:
        text = unicodedata.normalize("NFKC", _plain(line.source))
    if not _LETTER.search(text) or _MENU.fullmatch(text.strip("【】《》・ ")):
        return None
    if boundary(text) and not _QUOTE.search(text):
        return None
    speaker = line.speaker.strip()
    if not _NAME.fullmatch(speaker):
        label = _LABEL.match(text)
        speaker = (label[1] or label[2]) if label else ""
    if not speaker and text in ("はい", "いいえ"):
        return None
    # Prefer named dialogue with concrete relationships or setting details. Short
    # standalone names remain eligible even if no dialogue has been exported.
    score = 3 * bool(speaker) + 3 * bool(_QUOTE.search(text))
    score += 2 * bool(_PROPER.search(text)) + 2 * bool(_DETAIL.search(text))
    score += 2 * (8 <= len(text) <= 240) + (text[-1] in "。!?…")
    return _Row(position, line.scene, unicodedata.normalize("NFKC", speaker).casefold(), score)


def sample(lines: tuple[Line, ...], limit: int) -> tuple[int, ...]:
    """Pick short same-scene excerpts without treating a project ID as an offset."""
    if type(limit) is not int or not 1 <= limit <= 4096:
        raise ValueError("抽样条数应为 1 至 4096 之间的整数。")
    rows, ids = {}, set()
    for position, line in enumerate(lines):
        if type(line.id) is not int or line.id < 1:
            raise ValueError("抽样需要有效的正整数行号。")
        if line.id not in ids and (row := _candidate(position, line)):
            rows[position] = row
            ids.add(line.id)
    if len(rows) <= limit:
        return tuple(lines[pos].id for pos in rows)

    positions = tuple(rows)
    chosen, scenes, speakers = {}, set(), set()

    def rank(row):
        return (
            row.score
            + 4 * (row.scene not in scenes)
            + 5 * bool(row.speaker and row.speaker not in speakers)
        )

    def take(row):
        chosen[row.position] = row
        scenes.add(row.scene)
        speakers.add(row.speaker)

    def spread(count, *, edges=False):
        available = [row for pos, row in rows.items() if pos not in chosen]
        # Use ranks among eligible rows. A long menu dump must not consume a stratum.
        for part in range(count):
            lo = part * len(available) // count
            hi = (part + 1) * len(available) // count
            middle = (lo + hi - 1) // 2
            if edges and count > 1 and part == 0:
                hi, middle = middle + 1, lo
            elif edges and count > 1 and part == count - 1:
                lo, middle = middle, hi - 1
            best = max(range(lo, hi), key=lambda i: (rank(available[i]), -abs(i - middle)))
            take(available[best])

    def diversify(goal):
        # Group rare scenes and speakers separately so a very long scene cannot
        # drown out a short introduction or a character with one appearance.
        extra = goal - len(chosen)
        for field, seen, slots in (("speaker", speakers, extra // 2), ("scene", scenes, extra)):
            if len(chosen) >= goal:
                return
            if not slots:
                continue
            groups = defaultdict(list)
            for row in rows.values():
                key = getattr(row, field)
                if key != "" and key not in seen:
                    groups[key].append(row)
            units = list(groups.values())
            count = min(slots, goal - len(chosen), len(units))
            for part in range(count):
                lo = part * len(units) // count
                hi = (part + 1) * len(units) // count
                # The first appearance of every recurring actor may be in the
                # opening scene. Spread equally useful appearances over the game.
                center = positions[(2 * part + 1) * len(positions) // (2 * count)]
                group = chain.from_iterable(units[lo:hi])
                take(max(group, key=lambda row: (rank(row), -abs(row.position - center))))
        if len(chosen) < goal:
            spread(goal - len(chosen))

    # Reserve roughly two fifths for adjacent replies, unless the budget only
    # permits a beginning, middle and end. Spend unused context slots on coverage.
    anchors = min(limit, max(3, (limit * 3 + 4) // 5))
    spread(min(anchors, max(3, (anchors + 1) // 2)), edges=True)
    diversify(anchors)
    for row in tuple(chosen.values()):
        if len(chosen) == limit:
            break
        neighbors = [
            rows[pos]
            for pos in (row.position - 1, row.position + 1)
            if pos in rows and rows[pos].scene == row.scene
        ]
        if neighbors and not any(n.position in chosen for n in neighbors):
            take(max(neighbors, key=rank))
    diversify(limit)
    return tuple(lines[pos].id for pos in sorted(chosen))
