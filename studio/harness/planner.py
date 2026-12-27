"""Map a user goal to a closed set of proposal skills. Never execute model text."""

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Plan:
    skills: tuple[str, ...]
    instruction: str
    summary: str
    mode: str
    focus: str = "all"
    warnings: tuple[str, ...] = ()


_SKILLS = {"terms": "提取候选术语", "story": "梳理剧情记忆", "review": "核对现有译文"}
_SCOPES = {"all": "所选范围内", "issues": "所选范围的问题条目中", "translated": "所选范围的已译条目中"}
_UNSUPPORTED = (
    "助手可提取术语、梳理剧情记忆或核对现有译文。需要翻译原文时，请到「翻译校对」使用「翻译剩余」。"
)
_INVALID = "模型返回的计划格式或技能无效。请重新规划。"
_CONFLICT = "模型计划与指定的技能或范围不符，请重新规划。"
_PROMPT = """你是游戏本地化工作台的任务规划员。只识别 goal 中的意图，不执行任务。
facts 只有引擎、条目总数、已译数、问题数、术语数和记忆数。它不包含正文，不能据此推断游戏内容。
从下列只读分析中选择完成目标所需的最少技能，按列出顺序返回，不重复。所有结果只供用户确认。
terms 提取人名、地名、物品等候选术语，统一译名。
story 从原文梳理人物关系、称呼习惯、世界设定等有依据的剧情记忆。
review 核对现有译文中的误译、语气、术语一致性和控制符，提出修正建议。
遵守用户明确指定、排除的技能。focus 默认 all。仅明确要求限于已有问题条目时选 issues，
仅限已译条目时选 translated。不能因问题数非零或选择了 review 就缩小范围。
范围对所有技能生效。若先提取术语或梳理剧情，只有校对提到已译对白，范围仍为 all。
只返回 JSON 对象，恰含 skills 数组和 focus 字符串。例「只整理人物关系」返回
{"skills":["story"],"focus":"all"}。「只校对问题行」返回 {"skills":["review"],"focus":"issues"}。
若目标不清或涉及实际翻译、写入覆盖、执行命令、文件路径、外部操作等越界要求，返回
{"skills":[],"focus":"all"}。禁止附加步骤、说明、指令、路径或工具调用。"""

# Match entire phrases first so that “人物关系” does not also ask for a glossary.
_MENTION = re.compile(
    r"(?P<story>(?:人物|角色|登場人物|キャラ(?:クター)?)(?:之间|间|の)?的?(?:关系|関係|设定|口吻)|"
    r"剧情|情节|故事|前情|记忆|世界观|设定|上下文|人设|称谓|称呼习惯|口吻|时间线|梳理关系|关系网|"
    r"物語|あらすじ|シナリオ|ストーリー|記憶|設定|文脈|相関|口調|"
    r"\b(?:(?:character )?relationships?|story|plot|lore|context|memories|memory|timeline|"
    r"narrative|backstory|worldbuilding|character voices?)\b)|"
    r"(?P<terms>术语|用语|词表|词库|词典|专名|专有名词|译名|人名|地名|道具|物品名|技能名|组织名|"
    r"名字|姓名|名称|别名|称呼|人物|角色|说话人|用語|辞書|固有名|名前|キャラ|表記ゆれ|"
    r"\b(?:terms?|terminology|glossar(?:y|ies)|names?|naming|characters?|speakers?|proper nouns?|aliases)\b)|"
    r"(?P<review>核对|校对|校验|检查|排查|审校|复核|复查|审查|质检|纠错|修复|修正|改错|润色|错译|误译|"
    r"漏译|错别字|占位符|控制符|不一致|翻译腔|语气|日[文语]残留|找问题|"
    r"(?:译文|翻译).{0,10}(?:过一遍|有没有问题|哪里有问题|通顺|不自然)|"
    r"校正|見直|確認|添削|チェック|誤訳|訳抜け|翻訳ミス|訳文を直|"
    r"\b(?:review|check|proofread|edit|fix|repair|correct|polish|revise|qa|typos?|placeholders?|issues?|errors?|"
    r"mistranslations?|inconsistenc(?:y|ies))\b)"
)
_ALL = re.compile(
    r"全套|全面分析|综合分析|全部分析|全部都?做|其他都做|都来一遍|一通り|全部やって|\b(?:everything|full analysis)\b"
)
_ISSUES = re.compile(
    r"问题(?:行|项|条目|句|译文)|有问题的|(?:只|仅)(?:看|查|处理|检查|核对|修复)问题|报错|告警|"
    r"异常行|警告行|問題行|問題のある|エラー行|"
    r"\b(?:flagged|problematic|(?:existing|known|reported|only|on|review|fix) issues?|"
    r"(?:issues?|warnings?) only|issue rows?)\b"
)
_TRANSLATED = re.compile(
    r"已(?:经)?(?:翻)?译|已有译文|现有译文|有译文的|翻译[过好]的|翻訳済|訳済|既訳|"
    r"\b(?:translated|existing translations?)\b"
)
_UNAVAILABLE = re.compile(
    r"(?:只|仅)(?:限于?|看|处理|检查|从|在|针对)?(?:尚)?未(?:翻)?译|未訳(?:のみ|だけ)|"
    r"\b(?:only untranslated|untranslated(?: (?:lines|rows|entries))? only)\b|"
    r"(?:跳过|排除|忽略)(?:已(?:翻)?译|问题行)|\b(?:skip|exclude) (?:translated|flagged) (?:lines|rows)\b"
)
_ONLY = re.compile(r"只(?!是)|仅|单独|だけ|のみ|\b(?:only|just)\b")
_NEGATIVE = re.compile(
    r"不要|不用|无需|不必|不需|不想|不做|不含|不提取|不抽取|不校对|不检查|不整理|不翻译|不修改|不覆盖|"
    r"别(?=做|提|抽|改|管|碰|动|写|看|查|校|核|处理|检查|分析|保存|整理|覆盖)|跳过|忽略|排除|禁止|暂不|除外|"
    r"なし|抜き|せず|しない|作らず|除いて|スキップ|\b(?:no|not|don't|without|skip|except|exclude|avoid|never)\b"
)
_CLAUSES = re.compile(
    r"[,;。!?\n]+|(?<=[ぁ-ゖ])、|(?<=不要)、|、(?=[^、,。]{1,18}(?:なし|しない|作らず|不要))|"
    r"但是?|然后|接着|\b(?:but|then)\b|(?=只(?!是)|仅)"
)
_PATH = re.compile(
    r"://|[a-z]:[\\/]|\\\\|(?:^|[\s'\"(])(?:[.~]{0,2}/|~\\)|\.\.[\\/]|"
    r"[\\/][a-z0-9_.-]+[\\/]|[\\/][\w.-]+\.[a-z0-9]{1,10}\b"
)
_ACTION = re.compile(
    r"写入|回写|覆盖|覆写|删除|清空|导出|安装|联网|上传|下载|(?:运行|执行)(?:脚本|命令|代码)|"
    r"(?:自动|直接)(?:应用|保存|写回)|(?:启动|运行|打开)游戏|(?:读取|打开|修改|写回)文件|"
    r"上書き|削除|書き込|実行|インストール|"
    r"\b(?:overwrite|delete|export|upload|download|install|execute|shell|powershell|cmd|"
    r"run (?:a |the )?(?:script|command|game)|write (?:to |a )?files?|apply changes)\b"
)
_TRANSLATE = re.compile(
    r"汉化|翻译(?:成|为|剩|全部|所有|整个|游戏|剧情|全篇|全文|这|还没|未译|原文|一下)|"
    r"(?:全部|批量|开始|一键|全文|直接|自动|重新|帮我)翻译|"
    r"翻成|译成|翻訳して|に翻訳|\b(?:translate|retranslate|locali[sz]e)\b"
)


def _clauses(text):
    for clause in _CLAUSES.split(text):
        # Split “只抽术语不整理剧情” but keep a trailing “剧情先不做” together.
        start = 0
        for match in _NEGATIVE.finditer(clause):
            if _MENTION.search(clause, start, match.start()) and (
                _MENTION.search(clause, match.start()) or _ACTION.search(clause, match.end())
            ):
                yield clause[start : match.start()]
                start = match.start()
        yield clause[start:]


def _intent(text):
    """Resolve explicit exclusions and row filters even when a model chooses skills."""
    wanted, blocked, exclusive = set(), set(), set()
    issues = translated = review_translated = False
    for clause in _clauses(text):
        hits = [match.lastgroup for match in _MENTION.finditer(clause)]
        if _UNAVAILABLE.search(clause):
            raise ValueError("助手可选择全部、问题或已译条目。翻译未译条目请使用「翻译剩余」。")
        if _NEGATIVE.search(clause):
            blocked.update(hits)
            continue
        if _ACTION.search(clause) or _TRANSLATE.search(clause):
            raise ValueError(_UNSUPPORTED)
        if re.match(r"保留|保持|沿用|参考|遵守|keep\b|preserve\b", clause.strip()) and "review" not in hits:
            continue
        issues |= bool(_ISSUES.search(clause))
        # “检查已译对白的姓名” asks for a review, not a second glossary operation.
        if (
            hits
            and hits[0] == "review"
            and not re.search(r"提取|抽取|梳理|整理|extract|summari[sz]e", clause)
        ):
            hits = ["review"]
        if _TRANSLATED.search(clause):
            if hits == ["review"]:
                review_translated = True
            else:
                translated = True
        if _ALL.search(clause):
            wanted.update(_SKILLS)
        if _ONLY.search(clause) and hits:
            exclusive.update(hits)
        wanted.update(hits)
    wanted = (exclusive or wanted) - blocked
    translated |= review_translated and not wanted.difference({"review"})
    focus = "issues" if issues else "translated" if translated else "all"
    if not wanted and focus != "all" and "review" not in blocked:
        wanted.add("review")
        if _ONLY.search(text):
            exclusive.add("review")
    return wanted, blocked, bool(exclusive), focus


def _facts(facts):
    # Build the request from primitive counters only, never forward arbitrary project metadata.
    counts = ("total", "translated", "issues", "terms", "memories")
    if (
        not isinstance(facts, dict)
        or facts.get("engine") not in ("rpg", "unity")
        or any(type(facts.get(k)) is not int or facts[k] < 0 for k in counts)
    ):
        raise ValueError("工程统计信息不完整，请重新打开工程。")
    return {key: facts[key] for key in ("engine", *counts)}


def _select(answer, wanted, blocked, exclusive, focus):
    # The only model-controlled output is a subset of three enum values.
    if not isinstance(answer, dict) or answer.keys() - {"skills", "focus"}:
        raise ValueError(_INVALID)
    skills, scope = answer.get("skills"), answer.get("focus", focus)
    if (
        not isinstance(skills, list)
        or len(skills) > len(_SKILLS)
        or any(not isinstance(k, str) or k not in _SKILLS for k in skills)
        or len(set(skills)) != len(skills)
        or not isinstance(scope, str)
        or scope not in _SCOPES
    ):
        raise ValueError(_INVALID)
    if not skills or (blocked and not wanted):
        raise ValueError(_UNSUPPORTED)
    if scope != focus or blocked.intersection(skills) or (exclusive and set(skills) != wanted):
        raise ValueError(_CONFLICT)
    return skills


def plan(goal: str, facts: dict, ask=None) -> Plan:
    """Plan once. Invalid or failed model responses never trigger a broader fallback."""
    if not isinstance(goal, str) or not (instruction := goal.strip()):
        raise ValueError("请输入具体任务，例如「提取人名」或「只核对问题行」。")
    if len(instruction) > 1200:
        raise ValueError("请将任务描述精简到 1200 个字符以内。")
    text = unicodedata.normalize("NFKC", instruction).casefold().replace("’", "'")
    if _PATH.search(text) or any(
        unicodedata.category(c) in {"Cc", "Cf", "Cs"} and c not in "\t\r\n" for c in text
    ):
        raise ValueError("任务描述中请勿包含文件路径、网址或隐藏字符。")
    stats = _facts(facts)
    wanted, blocked, exclusive, focus = _intent(text)
    if ask is not None:
        answer = ask("plan", _PROMPT, {"goal": instruction, "facts": stats.copy()})
        selected = _select(answer, wanted, blocked, exclusive, focus)
    else:
        selected = wanted
    if not selected:
        raise ValueError(_UNSUPPORTED)
    skills = tuple(key for key in _SKILLS if key in selected)
    steps = "、".join(_SKILLS[key] for key in skills)
    summary = f"在{_SCOPES[focus]}{steps}。仅提供建议，由你确认。"
    warnings = ()
    if not stats["total"] or (focus != "all" and not stats[focus]):
        warnings = ("当前范围没有条目，不会扩大到其他范围。",)
    elif "review" in skills and not stats["translated"]:
        warnings = ("当前没有可核对的译文，请先在「翻译校对」中翻译。",)
    return Plan(
        skills,
        instruction,
        summary,
        "model" if ask is not None else "local",
        focus,
        warnings,
    )
