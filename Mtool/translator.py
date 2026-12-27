"""OpenAI-compatible chat and Responses translation for Japanese game text."""

import re
import time
import unicodedata

import requests

if __package__:
    from . import responses_api
    from .game_text import BREAK, MARKER, RESOURCE, needs_translation, tokens, signature, restore_quotes
    from .semantics import check_rules, RULE_HINT, RuleMismatch
    from .glossary import Glossary, Protection
    from .context import Window
    from .story_notes import format_notes, select_notes, visible_story_text
else:
    import responses_api
    from game_text import BREAK, MARKER, RESOURCE, needs_translation, tokens, signature, restore_quotes
    from semantics import check_rules, RULE_HINT, RuleMismatch
    from glossary import Glossary, Protection
    from context import Window
    from story_notes import format_notes, select_notes, visible_story_text


class TranslationError(RuntimeError):
    """Transport failure or unusable model output. No partial result may be saved."""


class InvalidOutput(TranslationError):
    pass


class ChangedControl(InvalidOutput):
    """A retry can shield raw control tokens while keeping the same response checks."""


class ChangedRule(InvalidOutput):
    """A threshold or another explicit numeric constraint changed."""


_KANA = re.compile(r"[\uff66-\uff9f]+")
_SEPARATORS = re.compile(f"({BREAK.pattern})")
_GAL_SYSTEM = (
    "你是一个视觉小说翻译模型，可以通顺地使用给定的术语表以指定的风格将日文翻译成简体中文，"
    "并联系上下文正确使用人称代词，注意不要混淆使役态和被动态的主语和宾语，"
    "不要擅自添加原文中没有的特殊符号，也不要擅自增加或减少换行。"
)
_SAKURA_SYSTEM = (
    "你是一个轻小说翻译模型，可以流畅通顺地以日本轻小说的风格将日文翻译成简体中文，"
    "并联系上下文正确使用人称代词，不擅自添加原文中没有的代词。"
)
_SIMPLE_PROMPT = "将下面的日文文本翻译成中文："


def _model_text(text):
    # Normalize voiced kana in prose only. Do not change a plugin argument or a path.
    if not _KANA.search(text):
        return text
    def convert(s):
        return _KANA.sub(lambda m: unicodedata.normalize("NFKC", m[0]), s)
    parts, start = [], 0
    for item in tokens(text):
        parts.extend((convert(text[start:item.start]), text[item.start:item.end]))
        start = item.end
    return "".join(parts) + convert(text[start:])


def make_request(text, config, history=(), hints=(), *, source=None):
    terms = config["terms"].prompt(text, config["dict_mode"].lower() == "full")
    # Source is used only for local matching. The model still receives masked text.
    notes = config.get("story_notes")
    reference = format_notes(select_notes(text if source is None else source, notes)) if notes else ""
    glossary = "\n".join(filter(None, [*hints, terms, reference]))
    family = config["model_type"]
    version = str(config["model_version"]).lower().removeprefix("v")
    messages = []
    if family == "galtransl":
        # v3.7/v3.8 and v4-4B-2601 share this history + glossary format.
        messages.append({"role": "system", "content": _GAL_SYSTEM})
        user = ""
        if history:
            user = "历史翻译：" + "\n".join(dst for _, dst in history) + "\n\n"
        user += "参考以下术语表（可为空，格式为src->dst #备注）：\n" + glossary + "\n\n"
        if version == "2.6":
            user += "根据上述术语表的对应关系和备注，结合历史剧情和上下文，以流畅的风格将下面的文本从日文翻译成简体中文："
            temperature = 0.2
        else:
            user += "根据以上术语表的对应关系和备注，结合历史剧情和上下文，将下面的文本从日文翻译成简体中文：\n"
            temperature = 0.3
        top_p = 0.8
    else:
        temperature, top_p = 0.1, 0.3
        # Sakura v2.0beta1 omits system and requires paired history messages.
        if family != "sakura2" and version not in {"2", "2.0", "2.0beta1"}:
            system = {
                "0.8": "你是一个简单的日文翻译模型，将日文翻译成简体中文。",
                "0.9": "你是一个轻小说翻译模型，可以流畅地将日文翻译成简体中文，并正确使用人称代词。",
            }.get(version, _SAKURA_SYSTEM)
            messages.append({"role": "system", "content": system})
        for src, dst in history:
            messages.append({"role": "user", "content": _model_text(src)})
            messages.append({"role": "assistant", "content": dst})
        user = _SIMPLE_PROMPT
        if glossary and version != "0.8":
            user = "根据以下术语表（可以为空）：\n" + glossary + "\n将下面的日文文本根据对应关系和备注翻译成中文："
        elif reference:
            user = reference + "\n" + user
    messages.append({"role": "user", "content": user + _model_text(text)})
    if config.get("temperature") is not None:
        temperature = config["temperature"]
    if config.get("top_p") is not None:
        top_p = config["top_p"]
    return {
        "model": config["model"], "messages": messages, "temperature": temperature,
        "top_p": top_p, "max_tokens": config["max_tokens"], "stream": False,
    }


def _parse_reply(response, max_tokens):
    try:
        body = response.json()
        choice = body["choices"][0]
        reason = choice.get("finish_reason")
        usage = body.get("usage") or {}
        if reason == "length" or (not reason and usage.get("completion_tokens", 0) >= max_tokens):
            raise InvalidOutput("译文被截断，请增加 max_tokens 或减小 batch_size")
        if reason not in (None, "stop", "eos"):
            raise InvalidOutput("模型未正常完成翻译")
        content = choice["message"]["content"]
    except (KeyError, TypeError, IndexError, ValueError, AttributeError) as exc:
        raise InvalidOutput("响应缺少有效的 choices[0].message.content") from exc
    if not isinstance(content, str) or not content.strip():
        raise InvalidOutput("模型返回空译文")
    return content.strip().removeprefix(_SIMPLE_PROMPT).removesuffix("<|im_end|>").strip()


def _validate(original, translation):
    text = restore_quotes(original, translation.strip())
    if text.endswith("。") and not original.rstrip().endswith("。"):
        text = text[:-1]
    if text.endswith("。」") and not original.rstrip().endswith("。」"):
        text = text[:-2] + "」"
    if not text or re.search(r"</?think>", text, re.I) or "\0" in text:
        raise InvalidOutput("模型输出为空或含思考内容")
    if RESOURCE.search(text) and original.strip() != text:
        raise InvalidOutput("译文含新增的资源路径")
    if signature(original) != signature(text):
        raise ChangedControl("RPGMaker 控制符不匹配")
    try:
        check_rules(original, text)
    except RuleMismatch as exc:
        raise ChangedRule(str(exc)) from None
    leading = original[:len(original) - len(original.lstrip())]
    trailing = original[len(original.rstrip()):]
    return leading + text + trailing


def _request(lines, config, history, api_idx, cancelled, hints=(), source=None):
    url = config["endpoint"][api_idx]
    stronger = None
    retry_hints = list(hints)
    data = make_request("\n".join(lines), config, history, hints, source=source)
    use_responses = config["api_protocol"] == "responses"
    if use_responses:
        data = responses_api.request(data)
    headers = {}
    if config.get("api_key"):
        headers["Authorization"] = "Bearer " + config["api_key"]
    for attempt in range(config["retries"] + 1):
        if cancelled():
            raise TranslationError("已取消")
        try:
            with requests.Session() as session:
                # The web workbench must not inherit proxy settings or .netrc credentials.
                session.trust_env = config["trust_env"]
                response = session.post(
                    url, json=data, headers=headers, timeout=config["timeout"], allow_redirects=False,
                )
            status = response.status_code
            if status in (408, 429) or 500 <= status < 600:
                error = TranslationError(f"HTTP {status}")
            elif not 200 <= status < 300:
                raise TranslationError(f"HTTP {status}，请检查 endpoint、模型名称和密钥")
            else:
                if use_responses:
                    try:
                        result = BREAK.split(responses_api.translation(response.json()).strip())
                    except responses_api.ResponseError as error:
                        raise TranslationError(str(error)) from None
                    except ValueError:
                        raise InvalidOutput("Responses 返回的内容不是有效 JSON") from None
                else:
                    result = BREAK.split(_parse_reply(response, config["max_tokens"]))
                if len(result) != len(lines):
                    raise InvalidOutput("译文行数不一致")
                if stronger:
                    masked = _validate(stronger.masked, result[0])
                    try:
                        result[0] = stronger.restore(masked)
                    except RuleMismatch as exc:
                        raise ChangedRule(str(exc)) from None
                    except ValueError as exc:
                        raise InvalidOutput(str(exc)) from None
                return [_validate(src, dst) for src, dst in zip(lines, result)]
        except requests.RequestException as exc:
            error = TranslationError(f"连接翻译服务失败（{type(exc).__name__}）")
        except InvalidOutput as exc:
            if len(lines) > 1:
                raise  # Split malformed batches instead of guessing row correspondence.
            error = (ChangedRule("数值条件保护失败，请检查译文和占位符")
                     if RULE_HINT in retry_hints and isinstance(exc, ChangedControl) else exc)
            if isinstance(exc, (ChangedRule, ChangedControl)) and attempt < config["retries"]:
                # Retry the original line. Reserved IDs (including user glossary locks)
                # keep their outer meanings even after new spans have been masked.
                shield = isinstance(exc, ChangedRule) or RULE_HINT in retry_hints
                if shield or any(t.kind == "control" for t in tokens(lines[0])):
                    stronger = Protection(lines[0], Glossary(), protect_all=True, keep_markers=True,
                                          protect_rules=shield)
                    notes = {hint.partition("->")[0]: hint for hint in hints}
                    retry_hints = [notes.get(hint.partition("->")[0], hint)
                                   for hint in stronger.hints(stronger.masked)]
                    if shield:
                        retry_hints.append(RULE_HINT)
                    if not needs_translation(stronger.masked):
                        try:
                            return [_validate(lines[0], stronger.restore(stronger.masked))]
                        except ValueError as invalid:
                            raise InvalidOutput(str(invalid)) from None
                    data = make_request(stronger.masked, config, history, retry_hints, source=source)
                    if use_responses:
                        data = responses_api.request(data)
            if not use_responses:
                data["frequency_penalty"] = 0.8
        if attempt == config["retries"] or cancelled():
            raise error
        time.sleep(min(0.5 * 2**attempt, 4))


def translate_text(text, config, history=(), api_idx=0, cancelled=lambda: False, *, selected_history=False):
    window = Window.from_config(config, history, selected=selected_history)
    return _translate_record(text, config, window, api_idx, cancelled)


def _translate_record(text, config, context, api_idx, cancelled):
    """Use the original display text for context selection, never a masked or translated name."""
    try:
        protection = Protection(text, config["terms"])
        # Keep empty lines: smart mode treats them as explicit breaks between scenes.
        parts = _SEPARATORS.split(protection.masked)
        # Project the complete record first: a custom attribute or script can
        # start on one display row and close on another. Hide ambiguous rows.
        note_rows = None
        if config.get("story_notes"):
            note_rows = visible_story_text(text).split("\n") if len(parts) > 1 else [text]
            if len(note_rows) != (len(parts) + 1) // 2:
                note_rows = [""] * ((len(parts) + 1) // 2)
        # An opening and closing display backtick may be in different requests.
        # Remove just those delimiters from the history view, never from the actual result.
        ticks = ({key for key, value in protection.mapping.items() if value == "`"}
                 if context.size and len(parts) > 1 and "`" in text else ())

        def history_line(value):
            if not ticks:
                return value
            return MARKER.sub(lambda m: " " if m[0] in ticks else m[0], value)

        for i in range(0, len(parts), 2):
            line = parts[i]
            source = protection.expand_source(history_line(line)) if context.size else line
            if ticks and line.strip() and not source.strip():
                continue  # A delimiter alone is not a blank scene break.
            if needs_translation(line):
                parts[i] = _request([line], config, context.for_text(source), api_idx,
                                    cancelled, protection.hints(line),
                                    note_rows[i // 2] if note_rows is not None else None)[0]
            if context.size and i + 1 < len(parts):
                # A line containing only pinned names can still be a completed turn.
                context.add(source, protection.expand(history_line(parts[i])))
        return protection.restore("".join(parts))
    except ValueError as exc:
        raise InvalidOutput(str(exc)) from None


def translate_batch(lines, config, history, api_idx, cancelled):
    """Return one translation or TranslationError per input, in source order."""
    context = history if isinstance(history, Window) else Window.from_config(config, history)
    if len(lines) > 1:
        try:
            plans, hints, start = [], [], 1
            for line in lines:
                plan = Protection(line, config["terms"], start=start)
                if not needs_translation(plan.masked):
                    raise InvalidOutput("仅含锁定专名或控制符")
                plans.append(plan)
                start = plan.next
                hints.extend(plan.hints(plan.masked))
            source = "\n".join(lines) if context.size or config.get("story_notes") else None
            previous = context.for_text(source) if context.size else ()
            translated = _request([p.masked for p in plans], config, previous, api_idx, cancelled, hints, source)
            return [p.restore(t) for p, t in zip(plans, translated)]
        except (InvalidOutput, ValueError):
            pass
        except TranslationError as exc:
            return [exc] * len(lines)
    results = []
    for i, text in enumerate(lines):
        try:
            # A partial multi-line translation must not enter later prompts if restoration fails.
            local = context.copy() if i + 1 < len(lines) and BREAK.search(text) else context
            translated = _translate_record(text, config, local, api_idx, cancelled)
            results.append(translated)
        except TranslationError as exc:
            translated = None
            results.append(exc)
        if i + 1 < len(lines):
            context.add(text, translated)
    return results
