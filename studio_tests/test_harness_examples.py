"""Synthetic selection histories. No models, profiles or game files are involved."""

import unittest

from studio.harness.examples import contexts
from studio.harness.types import Line


def approved(number, source="こんばんは。", *, speaker="", scene=1, target="晚上好。", issues=()):
    return Line(number, source, target, speaker, scene, True, issues)


def recalled(rows, query):
    batches = [(line,) for line in rows] + [(query,)]
    return [row.id for row in contexts(batches)[-1]]


class ApprovedExamples(unittest.TestCase):
    def test_distant_speaker_recalled_across_label_styles_and_widths(self):
        filler = [approved(i, f"第{i}番の客「お休み」") for i in range(2, 42)]
        for label, name in (
            ("【ミカ】お先に。", "ﾐｶ"),
            (r"\C[2]ユナ\C[0]「またね」", "ユナ"),
            ("リオ『おはよう』", "リオ"),
            ("Ａｌｉｃｅ：何時？", "alice"),
        ):
            with self.subTest(label=label):
                rows = [approved(1, label), *filler]
                self.assertEqual(recalled(rows, Line(48, "戻ったよ。", speaker=name, scene=1)), [1, 40, 41])
        rows = [approved(1, "お先に。", speaker="ﾐｶ"), *filler]
        self.assertEqual(recalled(rows, Line(60, "ミカ「戻ったよ」", scene=1)), [1, 40, 41])

    def test_mentions_do_not_evict_a_distant_actual_speaker(self):
        rows = [approved(1, "またね。", speaker="ミカ")]
        rows.extend(approved(i, f"リオ「ミカの話だよ。{i}」") for i in range(2, 30))
        self.assertEqual(recalled(rows, Line(30, "ミカ「どうしたの？」", scene=1)), [1, 28, 29])

    def test_shared_name_and_phrase_beat_unrelated_recent_dialogue(self):
        rows = [approved(2, "ユナが呼んでいる。"), approved(9, "星の鍵を預かった。")]
        rows.extend(approved(i, f"もうすぐ雨だね。{i}") for i in range(10, 40))
        self.assertEqual(recalled(rows, Line(51, "ユナに星の鍵を返した？", scene=1)), [2, 9, 39])
        # Translators' wording is not evidence of a shared name in the source.
        rows = [approved(1, "ミカンを食べたい。", target="ミカ"), *rows[2:]]
        self.assertEqual(recalled(rows, Line(50, "ミカの本はどこ？", scene=1)), [37, 38, 39])

    def test_only_checked_nonempty_clean_earlier_lines_are_eligible(self):
        valid = approved(1, "ミカ「見つけた」")
        batch = (
            valid,
            Line(3, "ミカ「開けて」", "美嘉「快开门」", scene=1),
            approved(7, "ミカ「待って」", target="   "),
            approved(9, "ミカ「来て」", issues=("数字异常",)),
            approved(13, "  "),
        )
        current = (approved(20, "ミカ「こんにちは」"), approved(28, "ミカ「こんばんは」"))
        later = (approved(80, "ミカ「またね」"),)
        self.assertEqual(contexts([batch, current, later]), [(), (valid,), (valid, *current)])
        # Even if a caller supplies a misordered selection, do not return a higher id.
        self.assertEqual(contexts([(valid,), later, current])[-1], (valid,))

    def test_mixed_batches_are_empty_and_only_the_last_scene_is_indexed_next(self):
        first = approved(1, "【ミカ】少し待って。")
        tail = approved(5, "【リオ】おはよう。", scene=2)
        mixed = (approved(2, scene=1), approved(3, scene=2), tail)
        same = (Line(9, "ミカ「待った？」", scene=2),)
        again = (Line(12, "ミカ「ただいま」", scene=1),)
        self.assertEqual(contexts([(first,), mixed, same, again]), [(), (), (mixed[1], tail), ()])
        self.assertEqual(contexts([(first,), (Line(2, "新しい場面", scene=2),), again]), [(), (), ()])

    def test_empty_input_and_sparse_ids_keep_batch_alignment_and_do_not_share_state(self):
        self.assertEqual(contexts([]), [])
        first = approved(54)
        query = (Line(500, "顔を上げて。", scene=1),)
        self.assertEqual(contexts([(), (first,), (), query]), [(), (), (), (first,)])
        self.assertEqual(contexts([query]), [()])

    def test_high_overlap_retrieves_the_best_old_match_only_once_in_source_order(self):
        rows = [approved(1, "ミカ「星の鍵を持ってる？」")]
        rows.extend(approved(i, f"ミカ「おめでとう。{i}」") for i in range(2, 35))
        query = Line(45, "【ミカ】あの星の鍵を渡して。", scene=1)
        self.assertEqual(recalled(rows, query), [1, 33, 34])

    def test_hundred_thousand_rows_with_a_common_speaker_and_one_rare_match(self):
        # A per-batch scan of all prior matches would touch hundreds of millions
        # of lines. The result must also retain the one rare match at the start.
        rows = [approved(1, "王家の宝珠が消えた。", speaker="ミカ")]
        rows.extend(approved(i, "今日は晴れだね。", speaker="ミカ") for i in range(2, 100_000))
        batches = [tuple(rows[i : i + 16]) for i in range(0, len(rows), 16)]
        batches.append((Line(100_000, "王家の宝珠はどこ？", speaker="ミカ", scene=1),))
        result = contexts(batches)
        self.assertEqual(len(result), len(batches))
        self.assertTrue(all(len(group) <= 3 for group in result))
        self.assertEqual([line.id for line in result[-1]], [1, 99_998, 99_999])
