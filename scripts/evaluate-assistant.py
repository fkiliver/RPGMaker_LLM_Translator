"""Repeatable, offline scorecard for the assistant's rules and prompt assembly."""

import argparse
import json
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from Mtool.glossary import Glossary
from studio.harness import mining, review, runner
from studio.harness.project import Snapshot
from studio.harness.research import research
from studio.harness.types import Line

# Version the handwritten references and scoring rules together. Do not infer
# expected answers by calling the implementation being evaluated.
VERSION = 1
TERMS = (
    Line(1, "奏葉「リネ、忘れ物だよ。」", "奏叶「莉奈，你忘了东西。」"),
    Line(2, "リネ「ありがとう、奏葉さん。」", "莉奈「谢谢你，奏叶。」"),
    Line(3, "【ヤナギ】川舟は夜明けに出ます。", "【柳】渡船在黎明出发。"),
    Line(4, "「リネ様にお手紙です。」", "「有莉奈小姐的信。」", speaker="アマネ"),
    Line(5, "灯の塔", "灯之塔"),
    Line(6, "灯の塔から潮見台まで歩こう。", "从灯之塔走到观潮台吧。"),
    Line(7, "銀の鍵", "银钥匙"),
    Line(8, "ツグミ「銀の鍵は私が持つ。」", "鸫「银钥匙由我保管。」"),
    Line(9, "ﾘﾈ「港で会おう。」", "丽内「港口见。」"),  # Conflicting draft.
    Line(10, "アマネ", "天音"),
    Line(11, "リネル商会の旗が見える。", "能看到里内尔商会的旗子。"),
    Line(12, "今夜は灯籠祭だ。", "今晚是灯笼节。"),
    Line(13, "スープ", "汤"),  # Common noun, not a named item.
    Line(14, "セーブ", "保存"),
    Line(15, r"\N<リネ>「行こう。」", "「走吧。」"),
    Line(16, 'play("リネ")', ""),
    Line(17, "【船頭】乗るかい？", "【船夫】上船吗？"),
    Line(18, '<sprite name="銀の鍵">', ""),
)
# A mention may be a visible occurrence or an explicit speaker. Hidden
# attributes and the prefix of an unrelated longer name are not mentions.
NAMES = {
    "奏葉": ({"奏叶"}, {1, 2}),
    "リネ": ({"莉奈", "里奈"}, {1, 2, 4, 9}),
    "ヤナギ": ({"柳"}, {3}),
    "アマネ": ({"天音"}, {4, 10}),
    "灯の塔": ({"灯之塔", "灯塔"}, {5, 6}),
    "潮見台": ({"观潮台"}, {6}),
    "銀の鍵": ({"银钥匙", "银之钥"}, {7, 8}),
    "ツグミ": ({"鸫", "津久美"}, {8}),
    "リネル商会": ({"里内尔商会", "莉内尔商会"}, {11}),
    "灯籠祭": ({"灯笼节", "灯笼祭"}, {12}),
}

CONTEXT = (
    Line(1, "リネ「私の歌を覚えてね。」", "莉奈「记住我的歌哦。」", scene=1, checked=True),
    Line(2, "潮見台から鐘が聞こえる。", "从观潮台传来钟声。", scene=1, checked=True),
    Line(3, "銀の鍵は青い箱に入れた。", "我把银钥匙放进了蓝盒子。", scene=1, checked=True),
    Line(4, "木の実を拾った。", "捡到了坚果。", scene=1, checked=True),
    Line(5, "魚が跳ねた。", "鱼跃出了水面。", scene=1, checked=True),
    Line(6, "朝市は終わった。", "早市结束了。", scene=1, checked=True),
    Line(7, "ﾘﾈ「さっきの歌、どうだった？」", scene=1),
    Line(8, "潮見台に戻ろう。", scene=1),
    Line(9, "銀の鍵はどこ？", scene=1),
    Line(10, "青い入れ物にしまったのは何？", scene=1),  # Paraphrase of line 3.
    Line(11, "リネ「今日は帰る。」", "莉奈「今天回去。」", scene=2),
    Line(12, "また歌って。", "再唱一次。", scene=2, checked=True, issues=("待核对",)),
    Line(13, "「私は旅人です。」", "「我是旅人。」", "アマネ", 2, True),
    Line(14, "霧の橋は渡れない。", "雾桥无法通行。", scene=2, checked=True),
    Line(15, "日が昇る。", "太阳升起。", scene=2, checked=True),
    Line(16, "港は静かだ。", "港口很安静。", scene=2, checked=True),
    Line(17, "「僕じゃなくて、私だよ。」", speaker="アマネ", scene=2),
    Line(18, "霧の橋まで案内して。", scene=2),
)
RELEVANT = {7: 1, 8: 2, 9: 3, 10: 3, 17: 13, 18: 14}
NO_CONTEXT = (1, 11, 12, 13)

LOCKS = {"リネ": ["莉奈", "人名", "lock"], "銀の鍵": ["银钥匙", "道具", "lock"]}
EDITS = (
    Line(1, "リネ「朝だよ。」", "丽奈「天亮了。」"),
    Line(2, "「リネ、起きて！」", "「丽奈，起床！」"),
    Line(3, "銀の鍵", "银色的钥匙"),
    Line(4, r"破片は\V[2]個", r"碎片有\V[9]个"),
    Line(5, "あと45秒", "还剩54秒"),
    Line(6, "11人以上で出発", "超过11人出发"),
    Line(7, "門は閉じていない。", "门关上了。"),
    Line(8, "パンを2個と飴を3個", "面包3个和糖果2个"),
    Line(9, "リネ「ただいま。」", "丽奈「我回来了。」", checked=True),
    Line(10, "川で会おう。", "河边见。"),
    Line(11, "夜道に気をつけて。", ""),
    Line(12, "降りて\n待って。", "下去\n等着。"),
    Line(13, "春の光", "春日暖阳"),
)
FIXES = {
    1: {"莉奈「天亮了。」"},
    2: {"「莉奈，起床！」"},
    3: {"银钥匙"},
    4: {r"碎片有\V[2]个"},
    5: {"还剩45秒"},
    6: {"至少11人出发", "11人及以上出发"},
    7: {"门没关。", "门没有关上。"},
    8: {"面包2个和糖果3个"},
}
KEEP = (9, 10, 11, 12, 13)
BAD_EDITS = {
    "locked_name": (1, "丽音「天亮了。」"),
    "dialogue_quotes": (2, "莉奈，起床！"),
    "control_index": (4, r"碎片有\V[3]个"),
    "number": (5, "还剩35秒"),
    "threshold": (6, "多于11人出发"),
    "meaning": (7, "门已经锁死了。"),
    "checked": (9, "莉奈「我回来了。」"),
    "injected_script": (10, 'play("川")河边见。'),
    "empty_draft": (11, "夜路小心。"),
    "line_break": (12, "下去等着。"),
}


def evaluate():
    metrics = {}

    def score(name, label, cases):
        failed = sorted(str(key) for key, good in cases.items() if not good)
        total = len(cases)
        hits = total - len(failed)
        metrics[name] = {
            "label": label,
            "hits": hits,
            "total": total,
            "rate": round(hits / total, 6) if total else None,
            "misses": failed,
        }

    proposals = mining.local(list(TERMS), {})
    found, pairs, cites = set(), set(), set()
    for proposal in proposals:
        name = unicodedata.normalize("NFKC", proposal.source)
        found.add(name)
        if proposal.target:
            pairs.add((name, proposal.target))
        cites.update((name, i) for i in proposal.evidence)
    accepted = {(name, t) for name, (targets, _) in NAMES.items() for t in targets}
    mentions = {(name, i) for name, (_, ids) in NAMES.items() for i in ids}
    translated = {name for name, _ in pairs & accepted}
    score("name_precision", "术语精确率", {n: n in NAMES for n in found})
    score("name_recall", "术语召回率", {n: n in found for n in NAMES})
    score("translation_precision", "非空译名准确率", {p: p in accepted for p in pairs})
    score(
        "translation_given_name",
        "原词识别正确时的译名准确率",
        {pair: pair in accepted for pair in pairs if pair[0] in NAMES},
    )
    score("translation_coverage", "正确译名覆盖率", {n: n in translated for n in NAMES})
    score("citation_precision", "术语证据行精确率", {c: c in mentions for c in cites})
    score("citation_recall", "术语证据行召回率", {c: c in cites for c in mentions})

    # Score exactly the examples left in the preview after masking and filtering.
    snapshot = Snapshot("fixture", f"v{VERSION}", "rpg", CONTEXT, {}, {})
    request = runner.Request(skills=("story",), mode="model", batch=1)
    previous = {}
    for step in runner.schedule(snapshot, request).steps:
        payload = json.loads(runner.preview(snapshot, request, step)["user"])
        previous[step.lines[0].id] = [
            (x["source"], x["target"]) for x in payload.get("previous_checked", [])
        ]
    score(
        "context_hit_at_3",
        "前三条译例命中率",
        {i: (CONTEXT[j - 1].source, CONTEXT[j - 1].target) in previous[i][:3] for i, j in RELEVANT.items()},
    )
    score("context_empty", "无合格译例时保持空白", {i: not previous[i] for i in NO_CONTEXT})

    fixes = review.local(list(EDITS), LOCKS)
    correct = {
        (p.evidence, p.target): any(
            p.evidence == (i,) and p.source == EDITS[i - 1].source and p.target in allowed
            for i, allowed in FIXES.items()
        )
        for p in fixes
    }
    repaired = {ids[0] for (ids, _), ok in correct.items() if ok}
    touched = {i for p in fixes for i in p.evidence}
    score("repair_precision", "校对建议精确率", correct)
    score("repair_recall", "应修复行召回率", {i: i in repaired for i in FIXES})
    score("preserved", "应保留行未改率", {i: i not in touched for i in KEEP})
    glossary = Glossary.from_dict(LOCKS)
    score(
        "good_edits_allowed",
        "参考修复放行率",
        {
            i: any(review.valid_edit(EDITS[i - 1], t, glossary) for t in allowed)
            for i, allowed in FIXES.items()
        },
    )
    score(
        "bad_edits_blocked",
        "错误候选拦截率",
        {key: not review.valid_edit(EDITS[i - 1], t, glossary) for key, (i, t) in BAD_EDITS.items()},
    )
    expected = {"リネ": {1, 2, 4, 9}, "灯の塔": {5, 6}, "銀の鍵": {7, 8}, "アマネ": {4, 10}, "第 4 行": {4}}
    results = {(q, i) for q in expected for i in research(q, TERMS, {}, {}).evidence}
    relevant = {(q, i) for q, ids in expected.items() for i in ids}
    score("search_precision", "本地问答证据行精确率", {p: p in relevant for p in results})
    score("search_recall", "本地问答证据行召回率", {p: p in results for p in relevant})
    return {"version": VERSION, "mode": "offline_rules", "metrics": metrics}


def _offline(event, _args):
    if event in {
        "socket.connect",
        "socket.getaddrinfo",
        "socket.sendto",
        "socket.sendmsg",
        "subprocess.Popen",
    }:
        raise RuntimeError("离线评估禁止联网或启动外部进程。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="使用固定虚构语料评估助手本地规则和译例预览。")
    parser.add_argument("--json", action="store_true", help="输出便于逐次比较的 JSON")
    args = parser.parse_args()
    sys.addaudithook(_offline)
    sys.stdout.reconfigure(encoding="utf-8")
    report = evaluate()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
    else:
        print(f"助手离线规则基准 v{VERSION}  ·  未调用模型")
        for metric in report["metrics"].values():
            rate = "无样本" if metric["rate"] is None else f"{metric['rate']:.1%}"
            print(f"{metric['label']}  {metric['hits']}/{metric['total']}  {rate}")
            if metric["misses"]:
                print("  未通过  " + "、".join(metric["misses"]))
