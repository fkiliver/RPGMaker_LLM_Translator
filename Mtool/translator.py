"""OpenAI-compatible chat and Responses translation for Japanese game text."""

import re
import time
import unicodedata
from collections import deque

import requests

if __package__:
    from . import responses_api
    from .game_text import CONTROLS, RESOURCE, needs_translation
else:
    import responses_api
    from game_text import CONTROLS, RESOURCE, needs_translation


class TranslationError(RuntimeError):
    """Transport failure or unusable model output. No partial result may be saved."""


class InvalidOutput(TranslationError):
    pass


_CONTROL_OR_KANA = re.compile(CONTROLS.pattern + r"|(?P<kana>[\uff66-\uff9f]+)", CONTROLS.flags)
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
    # Normalize kana runs together so voiced marks compose, without folding game syntax.
    def convert(match):
        return unicodedata.normalize("NFKC", match["kana"]) if match["kana"] else match[0]

    return "".join(
        line if RESOURCE.search(line.strip()) else _CONTROL_OR_KANA.sub(convert, line)
        for line in text.splitlines(keepends=True)
    )


def _glossary(config, text):
    if not config["use_dict"]:
        return ""
    return "\n".join(
        entry for source, entry in config["terms"].items()
        if config["dict_mode"].lower() == "full" or source in text
    )


def make_request(text, config, history=()):
    glossary = _glossary(config, text)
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
    messages.append({"role": "user", "content": user + _model_text(text)})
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
    text = translation.strip()
    if text.endswith("。") and not original.rstrip().endswith("。"):
        text = text[:-1]
    if text.endswith("。」") and not original.rstrip().endswith("。」"):
        text = text[:-2] + "」"
    if not text or re.search(r"</?think>", text, re.I) or "\0" in text:
        raise InvalidOutput("模型输出为空或含思考内容")
    if RESOURCE.search(text) and original.strip() != text:
        raise InvalidOutput("译文含新增的资源路径")
    if CONTROLS.findall(original) != CONTROLS.findall(text):
        raise InvalidOutput("RPGMaker 控制符不匹配")
    leading = original[:len(original) - len(original.lstrip())]
    trailing = original[len(original.rstrip()):]
    return leading + text + trailing


def _request(lines, config, history, api_idx, cancelled):
    url = config["endpoint"][api_idx]
    data = make_request("\n".join(lines), config, history)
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
                        result = responses_api.translation(response.json()).strip().splitlines()
                    except responses_api.ResponseError as error:
                        raise TranslationError(str(error)) from None
                    except ValueError:
                        raise InvalidOutput("Responses 返回的内容不是有效 JSON") from None
                else:
                    result = _parse_reply(response, config["max_tokens"]).splitlines()
                if len(result) != len(lines):
                    raise InvalidOutput("译文行数不一致")
                return [_validate(src, dst) for src, dst in zip(lines, result)]
        except requests.RequestException as exc:
            error = TranslationError(f"连接翻译服务失败（{type(exc).__name__}）")
        except InvalidOutput as exc:
            if len(lines) > 1:
                raise  # Split malformed batches instead of guessing row correspondence.
            error = exc
            if not use_responses:
                data["frequency_penalty"] = 0.8
        if attempt == config["retries"] or cancelled():
            raise error
        time.sleep(min(0.5 * 2**attempt, 4))


def translate_text(text, config, history=(), api_idx=0, cancelled=lambda: False):
    context = deque(history, maxlen=config["context_size"])

    # Never return a partially translated entry when a single line fails.
    def translate_line(match):
        line = match.group()
        if not needs_translation(line):
            return line
        translated = _request([line], config, context, api_idx, cancelled)[0]
        context.append((line, translated))
        return translated

    return re.sub(r"[^\r\n]+", translate_line, text)


def translate_batch(lines, config, history, api_idx, cancelled):
    """Return one translation or TranslationError per input, in source order."""
    if len(lines) > 1:
        try:
            return _request(lines, config, history, api_idx, cancelled)
        except InvalidOutput:
            pass
        except TranslationError as exc:
            return [exc] * len(lines)
    results = []
    for text in lines:
        try:
            translated = translate_text(text, config, history, api_idx, cancelled)
            if config["context_size"]:
                history = (*history, (text, translated))[-config["context_size"]:]
            results.append(translated)
        except TranslationError as exc:
            results.append(exc)
    return results
