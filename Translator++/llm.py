"""Translator++ 和手动脚本共享的提示词、HTTP 与本地 GGUF 后端。"""

from functools import lru_cache
from importlib.util import find_spec
import json
import math
import multiprocessing
import os
from pathlib import Path
import re
import sys

import httpx

# Standalone api.py is launched inside Translator++, outside the project import root.
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
from Mtool import responses_api
from Mtool.game_text import CONTROLS as _CONTROL, RESOURCE, needs_translation as contains_japanese


class TranslationError(Exception):
    """可向客户端显示的错误。不要包含密钥、请求文本或上游响应体。"""


def _get_glossary(gpt_dicts):
    lines = []
    for item in gpt_dicts:
        line = f"{item['src']}->{item['dst']}"
        if item.get("info"):
            line += f" #{item['info']}"
        lines.append(line)
    return "\n".join(lines)


def _request(prompt, text, history, glossary, max_tokens):
    """历史元素为 (原文, 译文)。兼容旧脚本传入的纯译文列表。"""
    pairs = [(None, h) if isinstance(h, str) else h for h in history]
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
    def __init__(self, prompt):
        if prompt not in ("galtransl", "sakura", "sakura2"):
            raise ValueError("LLM_PROMPT 应为 galtransl、sakura 或 sakura2")
        self.model_name = prompt
        mode = os.getenv("LLM_DICT_MODE", "Partial").lower().strip()
        if mode not in ("full", "partial"):
            raise ValueError("LLM_DICT_MODE 应为 Partial 或 Full")
        self.full_dictionary = mode == "full"
        self.max_tokens = int(os.getenv("LLM_MAX_TOKENS", "512"))
        self.retries = int(os.getenv("LLM_RETRIES", "2"))
        if self.max_tokens < 1 or not 0 <= self.retries <= 9:
            raise ValueError("LLM_MAX_TOKENS 必须为正数，LLM_RETRIES 应为 0 到 9")

    def request(self, text, history, glossary):
        return _request(self.model_name, text, history, glossary, self.max_tokens)


class HTTPBackend(Backend):
    def __init__(self, prompt, endpoint, model, timeout, api_key, protocol="chat_completions"):
        super().__init__(prompt)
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

    def translate(self, text, history=(), gpt_dicts=()):
        request = self.request(text, history, _get_glossary(gpt_dicts))
        return self.pool.apply_async(_process_translate, (request,))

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
        self.pool.close()
        self.pool.join()
        _translate_checked.cache_clear()


def worker_count():
    count = int(os.getenv("LLM_WORKERS", "2"))
    if count < 1:
        raise ValueError("LLM_WORKERS 必须大于 0")
    return count


def read_dictionary(fallback):
    """允许与 SakuraTranslator 共用 JSON 字典，未设置时保留脚本内的术语表。"""
    raw = os.getenv("LLM_DICT", "").strip()
    if not raw:
        return fallback
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("LLM_DICT 应为 JSON 对象")
    terms = []
    for source, entry in data.items():
        if isinstance(entry, str):
            entry = [entry]
        if (not source.strip() or not isinstance(entry, list) or len(entry) not in (1, 2)
                or not all(isinstance(item, str) for item in entry) or not entry[0].strip()):
            raise ValueError("LLM_DICT 每项应有非空原文，以及译文或 [译文, 备注]")
        terms.append({"src": source, "dst": entry[0], "info": entry[1] if len(entry) > 1 else ""})
    return terms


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


_BREAK = re.compile(r"\r\n?|\n")


def _layout(text):
    return [(bool(line.strip()), _CONTROL.findall(line), line if RESOURCE.search(line.strip()) else None)
            for line in _BREAK.split(text)]


@lru_cache(maxsize=1024)
def _translate_checked(llm, text, history, glossary):
    """只缓存校验通过的结果。每行的控制符顺序、空行和原换行符都应保持。"""
    counter = 0
    for _ in range(llm.retries + 1):
        mapping = {}

        def protect(match):
            nonlocal counter
            counter += 1
            key = f"控制符【{counter}】"
            mapping[key] = match.group()
            return key

        masked = _CONTROL.sub(protect, text)
        terms = "".join(f"{key}->{key}\n" for key in mapping) + glossary
        result = llm.complete(llm.request(masked, history, terms.rstrip()))
        if _layout(masked) == _layout(result):
            restored = _CONTROL.sub(lambda match: mapping[match.group()], result)
            if _layout(text) == _layout(restored):
                endings = iter(_BREAK.findall(text))
                return _BREAK.sub(lambda _: next(endings), restored)
    raise TranslationError(f"尝试 {llm.retries + 1} 次后，控制符或行结构仍与原文不一致")


def translate(llm, text, history=(), local_dicts=(), global_dicts=()):
    """支持列表、生成器和元组，按相关术语内容而非对象标识缓存。"""
    if not contains_japanese(text):
        return text
    # Mixed records can contain both dialogue and asset names. Never send resource lines for translation.
    if any(RESOURCE.search(line.strip()) for line in _BREAK.split(text)):
        local_dicts, global_dicts = tuple(local_dicts), tuple(global_dicts)
        return re.sub(r"[^\r\n]+", lambda match: translate(llm, match.group(), history, local_dicts, global_dicts), text)
    terms = list(local_dicts)
    terms.extend(item for item in global_dicts if llm.full_dictionary or item["src"] in text)
    return _translate_checked(llm, text, tuple(history), _get_glossary(terms))
