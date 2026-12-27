"""Translator++ 和手动脚本共享的提示词、HTTP 与本地 GGUF 后端。"""

from functools import lru_cache
from importlib.util import find_spec
from itertools import islice
import json
import math
import multiprocessing
from multiprocessing.pool import ThreadPool
import os
from pathlib import Path
import re
import sys

import httpx

# Standalone api.py is launched inside Translator++, outside the project import root.
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
from Mtool import responses_api
from Mtool.game_text import BREAK, needs_translation as contains_japanese, tokens, visible
from Mtool.glossary import Glossary, Term, Protection
from Mtool.semantics import RULE_ERROR, RULE_HINT, RuleMismatch
from Mtool.story_notes import format_notes, select_notes, validate_notes, visible_story_text


class TranslationError(Exception):
    """可向客户端显示的错误。不要包含密钥、请求文本或上游响应体。"""


def _request(prompt, text, history, glossary, max_tokens):
    """历史元素为 (原文, 译文)。兼容旧脚本传入的纯译文列表。"""
    # Direct GGUF callers can pass history that hasn't gone through the HTTP dialogue window.
    pairs = []
    for turn in history:
        src, dst = (None, turn) if isinstance(turn, str) else turn
        src = None if src is None else visible(src).strip()
        dst = visible(dst).strip()
        if dst and src != "":
            pairs.append((src, dst))
    messages = []
    if prompt == "galtransl":
        system = ("你是一个视觉小说翻译模型，可以通顺地使用给定的术语表以指定的风格将日文翻译成简体中文，"
                  "并联系上下文正确使用人称代词，注意不要混淆使役态和被动态的主语和宾语，"
                  "不要擅自添加原文中没有的特殊符号，也不要擅自增加或减少换行。")
        messages.append({"role": "system", "content": system})
        user = "历史翻译：" + "\n".join(dst for _, dst in pairs) + "\n\n" if pairs else ""
        user += f"参考以下术语表（可为空，格式为src->dst #备注）：\n{glossary}\n\n"
        user += "根据以上术语表的对应关系和备注，结合历史剧情和上下文，将下面的文本从日文翻译成简体中文：\n" + text
        temperature, top_p, penalty = 0.3, 0.8, 0.1
    elif prompt in ("sakura", "sakura2"):
        if prompt == "sakura":
            system = ("你是一个轻小说翻译模型，可以流畅通顺地以日本轻小说的风格将日文翻译成简体中文，"
                      "并联系上下文正确使用人称代词，不擅自添加原文中没有的代词。")
            messages.append({"role": "system", "content": system})
        for src, dst in pairs:
            if src is not None:
                messages.append({"role": "user", "content": src})
            elif prompt == "sakura2":
                continue  # v2 只接受成对的上下文。
            messages.append({"role": "assistant", "content": dst})
        if glossary:
            user = f"根据以下术语表（可以为空）：\n{glossary}\n将下面的日文文本根据对应关系和备注翻译成中文：{text}"
        else:
            user = "将下面的日文文本翻译成中文：" + text
        temperature, top_p, penalty = 0.1, 0.3, 0.2
    else:
        raise ValueError("LLM_PROMPT 应为 galtransl、sakura 或 sakura2")
    messages.append({"role": "user", "content": user})
    return dict(messages=messages, temperature=temperature, top_p=top_p,
                max_tokens=max_tokens, frequency_penalty=penalty)


def _content(response):
    try:
        choice = response["choices"][0]
        reason = choice.get("finish_reason")
        content = choice["message"]["content"]
    except (TypeError, KeyError, IndexError, AttributeError):
        raise TranslationError("模型响应缺少 choices[0].message.content") from None
    if reason not in (None, "stop", "eos"):
        raise TranslationError("模型未正常结束生成，请检查输出长度和模型配置")
    if not isinstance(content, str) or not content.strip():
        raise TranslationError("模型未返回有效译文")
    if re.search(r"</?think>", content, re.I) or "\0" in content:
        raise TranslationError("响应含思考内容或无效字符，请关闭模型的思考输出")
    return content


class Backend:
    def __init__(self, prompt, *, options=None):
        # Native clients supply isolated settings and never mutate process environment.
        setting = os.getenv if options is None else options.get
        if prompt not in ("galtransl", "sakura", "sakura2"):
            raise ValueError("LLM_PROMPT 应为 galtransl、sakura 或 sakura2")
        self.model_name = prompt
        mode = setting("LLM_DICT_MODE", "Partial").lower().strip()
        if mode not in ("full", "partial"):
            raise ValueError("LLM_DICT_MODE 应为 Partial 或 Full")
        self.full_dictionary = mode == "full"
        # The desktop's opt-in project snapshot is never inherited from the environment.
        self.story_notes = validate_notes(options.get("story_notes", {}) if options is not None else {})
        self.max_tokens = int(setting("LLM_MAX_TOKENS", "512"))
        self.sampling = {}
        for name, limit in (("temperature", 2), ("top_p", 1)):
            value = setting("LLM_" + name.upper())
            if value:
                if not 0 <= float(value) <= limit:
                    raise ValueError(f"{name} 应为 0 到 {limit} 之间的数值")
                self.sampling[name] = float(value)
        self.retries = int(setting("LLM_RETRIES", "2"))
        if self.max_tokens < 1 or not 0 <= self.retries <= 9:
            raise ValueError("LLM_MAX_TOKENS 必须为正数，LLM_RETRIES 应为 0 到 9")

    def request(self, text, history, glossary):
        result = _request(self.model_name, text, history, glossary, self.max_tokens)
        result.update(self.sampling)
        return result


class HTTPBackend(Backend):
    def __init__(self, prompt, endpoint, model, timeout, api_key, protocol="chat_completions", *, options=None):
        super().__init__(prompt, options=options)
        if protocol not in ("chat_completions", "responses"):
            raise ValueError("LLM_PROTOCOL 应为 chat_completions 或 responses")
        self.protocol = protocol
        if not model or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("LLM_MODEL 不能为空，LLM_TIMEOUT 必须为正数")
        self.endpoint = httpx.URL(endpoint)
        if (not self.endpoint.host or self.endpoint.scheme not in ("http", "https")
                or self.endpoint.userinfo or self.endpoint.fragment):
            raise ValueError("LLM_ENDPOINT 应为不含凭据或片段的完整 HTTP(S) 地址")
        if any(ord(char) < 33 or ord(char) > 126 for char in api_key):
            raise ValueError("LLM_API_KEY 应只包含可打印的 ASCII 非空白字符")
        self.model = model
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.client = httpx.Client(headers=headers, timeout=timeout, trust_env=False)

    def complete(self, request):
        try:
            body = {"model": self.model, "stream": False, **request}
            if self.protocol == "responses":
                body = responses_api.request(body)
            response = self.client.post(self.endpoint, json=body)
            response.raise_for_status()
            if self.protocol == "responses":
                return responses_api.translation(response.json())
            return _content(response.json())
        except responses_api.ResponseError as exc:
            raise TranslationError(str(exc)) from None
        except httpx.HTTPStatusError as exc:
            raise TranslationError(f"上游模型返回 HTTP {exc.response.status_code}") from None
        except httpx.TimeoutException:
            raise TranslationError("请求上游模型超时") from None
        except (httpx.HTTPError, ValueError):
            raise TranslationError("上游模型连接失败或返回无效的 JSON") from None

    def close(self):
        self.client.close()
        _translate_checked.cache_clear()


def _init_worker(model_path, devices, index):
    # Pool.starmap 不保证每个进程恰好运行一次任务。使用 initializer 固定每个进程的设备。
    global worker_path, worker_model
    with index.get_lock():
        device = devices[index.value % len(devices)]
        index.value += 1
    if device is not None:
        os.environ["CUDA_VISIBLE_DEVICES"] = device
    worker_path, worker_model = model_path, None


def _process_translate(request):
    global worker_model
    if worker_model is None:
        # 延迟到第一条任务再加载，初始化失败能传回主进程，不会反复重启 Pool。
        from llama_cpp import Llama
        worker_model = Llama(worker_path, n_gpu_layers=-1, n_ctx=2048, verbose=False)
    return _content(worker_model.create_chat_completion(repeat_penalty=1, **request))


class LLM(Backend):
    """保留原有 LLM(...).translate(...).get() 和 batch_translate 接口。"""

    def __init__(self, model_name, model_path, num_process, cuda_device):
        super().__init__(model_name)
        if num_process < 1 or num_process != len(cuda_device):
            raise ValueError("CUDA 设备数量须与进程数相符")
        if not Path(model_path).is_file():
            raise FileNotFoundError(f"找不到 GGUF 文件：{model_path}")
        if find_spec("llama_cpp") is None:
            raise RuntimeError("使用 LLM_GGUF 需要额外安装 llama-cpp-python")
        context = multiprocessing.get_context("spawn")
        self.pool = context.Pool(num_process, initializer=_init_worker,
                                 initargs=(model_path, cuda_device, context.Value("i", 0)))
        # Preserve AsyncResult.get() for legacy scripts. Only inference runs in the GPU processes.
        self.tasks = ThreadPool(num_process)

    def translate(self, text, history=(), gpt_dicts=()):
        return self.tasks.apply_async(translate, (self, text, tuple(history), tuple(gpt_dicts)))

    def batch_translate(self, datas):
        tasks = [self.translate(**data) for data in datas]
        return [task.get() for task in tasks]

    def complete(self, request):
        try:
            return self.pool.apply_async(_process_translate, (request,)).get()
        except TranslationError:
            raise
        except Exception as exc:
            raise TranslationError("本地 GGUF 推理失败，请检查模型文件、设备与上下文长度") from exc

    def close(self):
        self.tasks.close()
        self.tasks.join()
        self.pool.close()
        self.pool.join()
        _translate_checked.cache_clear()


def worker_count():
    count = int(os.getenv("LLM_WORKERS", "2"))
    if count < 1:
        raise ValueError("LLM_WORKERS 必须大于 0")
    return count


def _entries(items):
    for item in items:
        yield Term(item["src"], item["dst"], item.get("info",""), item.get("lock",False))


def read_dictionary(fallback):
    raw = os.getenv("LLM_DICT", "").strip()
    if raw:
        return Glossary.from_dict(json.loads(raw))
    return Glossary(_entries(fallback))


def create_backend(default_prompt="galtransl"):
    prompt = os.getenv("LLM_PROMPT", default_prompt).lower().strip()
    if path := os.getenv("LLM_GGUF"):
        devices = [s.strip() for s in os.getenv("LLM_CUDA_DEVICES", "").split(",") if s.strip()] or [None]
        return LLM(prompt, path, len(devices), devices)
    return HTTPBackend(
        prompt, os.getenv("LLM_ENDPOINT", "http://127.0.0.1:8080/v1/chat/completions"),
        os.getenv("LLM_MODEL", prompt).strip(), float(os.getenv("LLM_TIMEOUT", "120")),
        os.getenv("LLM_API_KEY", "").strip(),
        os.getenv("LLM_PROTOCOL", "chat_completions").strip().lower(),
    )


def outer_spans(text):
    """A display template may contain both '>' and line breaks. Only split around it."""
    opening = None
    for part in tokens(text):
        if text[part.start:part.end] == "`":
            if opening is None:
                opening = part.start
            else:
                yield opening, part.end, "literal"
                opening = None
        elif opening is None:
            yield part.start, part.end, part.kind
    if opening is not None:
        yield opening, len(text), "broken"


def logical_lines(text):
    cursor = 0
    for start, end, kind in outer_spans(text):
        if kind == "break":
            yield text[cursor:start], text[start:end]
            cursor = end
    yield text[cursor:], ""


def request_lines(text, backend):
    """Project complete markup before splitting the text into requests."""
    rows = None
    if getattr(backend, "story_notes", None) and BREAK.search(text):
        rows = iter(visible_story_text(text).split("\n"))
    for source, ending in logical_lines(text):
        note_source = None
        if rows is not None:
            # A single display template may cover several logical display rows.
            count = 1 + sum(t.kind == "break" for t in tokens(source)) if BREAK.search(source) else 1
            note_source = "\n".join(islice(rows, count))
        yield source, ending, note_source


@lru_cache(maxsize=1024)
def _translate_checked(llm, text, history, terms, valid=None, reference=""):
    # The immutable key includes only the facts actually sent for this source.
    glossary = Glossary(terms)
    counter = 1
    protect_rules = False
    for _ in range(llm.retries + 1):
        try:
            plan = Protection(text, glossary, protect_all=True, start=counter, protect_rules=protect_rules)
        except ValueError as error:
            raise TranslationError(str(error)) from None
        counter = plan.next
        if not contains_japanese(plan.masked):
            result = plan.masked
        else:
            hints = plan.hints(plan.masked)
            if protect_rules:
                hints.append(RULE_HINT)
            hints.extend(term.line() for term in terms if not term.lock)
            if reference:
                hints.append(reference)
            result = llm.complete(llm.request(plan.masked, history, "\n".join(hints)))
        try:
            if len(BREAK.findall(plan.masked)) != len(BREAK.findall(result)):
                continue
            endings = iter(BREAK.findall(plan.masked))
            restored = plan.restore(BREAK.sub(lambda _: next(endings), result))
            # The same words can be valid dialogue but corrupt an enclosing SG field.
            if valid is None or valid(restored):
                return restored
        except RuleMismatch:
            protect_rules = True
        except ValueError:
            continue
    if protect_rules:
        raise TranslationError(RULE_ERROR)
    raise TranslationError(f"尝试 {llm.retries + 1} 次后，控制符或行结构仍与原文不一致")


def translate(llm, text, history=(), local_dicts=(), global_dicts=(), *, valid=None, note_source=None):
    if not contains_japanese(text):
        return text
    local = {term.src: term for term in _entries(local_dicts)}
    glossary = global_dicts if isinstance(global_dicts, Glossary) else Glossary(_entries(global_dicts))
    if local:
        glossary = Glossary((*local.values(), *(t for t in glossary.entries if t.src not in local)))
    history = tuple(h if isinstance(h, str) else tuple(h) for h in history)
    # Preserve resource rows in mixed records without breaking a multi-line embedded expression.
    if BREAK.search(text) and any(kind == "resource" for _, _, kind in outer_spans(text)):
        return "".join(translate(llm, line, history, (), glossary, valid=valid, note_source=visible) + ending
                       for line, ending, visible in request_lines(text, llm))
    selected = glossary.entries if llm.full_dictionary else (term for _, _, term in glossary.matches(text))
    notes = getattr(llm, "story_notes", {})
    source = text if note_source is None else note_source
    reference = format_notes(select_notes(source, notes)) if notes else ""
    return _translate_checked(llm, text, history, tuple(dict.fromkeys(selected)), valid, reference)
