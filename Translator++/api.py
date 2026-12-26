"""Translator++ 的本地 Chat Completions 批量翻译服务。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing
import json
import logging
import os
import re

from fastapi import FastAPI, HTTPException, Request
import uvicorn

from llm import HTTPBackend, TranslationError, create_backend, read_dictionary, translate, worker_count
from Mtool.context import Window
from Mtool.game_text import tokens, visible

# 全局字典，只会将相关项传入模型。
global_dicts = [
    {"src": "原文", "dst": "译文", "info": "说明（可选）"}
]


def port():
    number = int(os.getenv("PORT", "1500"))
    if not 1 <= number <= 65535:
        raise ValueError("PORT 应为 1 到 65535")
    return number


@asynccontextmanager
async def lifespan(app):
    state = app.state
    state.history = int(os.getenv("LLM_HISTORY", "3"))
    state.mode = os.getenv("LLM_HISTORY_MODE","all")
    state.chars = int(os.getenv("LLM_HISTORY_CHARS","1024"))
    if not 0 <= state.history <= 1000 or state.mode not in ("all","smart") or not 16 <= state.chars <= 32768:
        raise ValueError("请检查 LLM_HISTORY、LLM_HISTORY_MODE、LLM_HISTORY_CHARS")
    state.workers = worker_count()
    state.terms = read_dictionary(global_dicts)
    with closing(create_backend()) as backend:
        if isinstance(backend, HTTPBackend):
            url = backend.endpoint
            upstream_port = url.port or (443 if url.scheme == "https" else 80)
            if url.host in {"127.0.0.1", "localhost", "::1", "0.0.0.0"} and upstream_port == port():
                raise ValueError("LLM_ENDPOINT 不能指向 Translator++ 服务自身")
        state.backend = backend
        # 全部请求共用线程上限，不根据一个批次的行数创建线程。
        with ThreadPoolExecutor(max_workers=state.workers) as executor:
            state.executor = executor
            yield


app = FastAPI(lifespan=lifespan)
_SG = re.compile(r"<SG[^:>\r\n<]*[:>]")


def _fields(data):
    # Only '>' outside a tag, call, quoted template or interpolated expression closes the field.
    if "<SG" not in data:
        return
    spans = iter(tokens(data))
    protected = next(spans, None)
    pos = 0
    while pos < len(data):
        while protected and pos >= protected.end:
            protected = next(spans, None)
        if protected and pos >= protected.start:
            pos = protected.end
            continue
        start = _SG.match(data, pos)
        if not start:
            pos += 1
            continue
        pos = start.end()
        if start[0].endswith(">"):
            yield pos-1, pos-1
            continue
        value = pos
        while pos < len(data):
            while protected and pos >= protected.end:
                protected = next(spans, None)
            if protected and pos >= protected.start:
                pos = protected.end
            elif data[pos] == ">":
                yield value, pos
                pos += 1
                break
            else:
                pos += 1
        else:
            raise TranslationError("SG 标签未闭合，请检查原文")


def data_translate(state, data, history):
    fields = list(_fields(data))
    if not fields:
        return translate(state.backend, data, history, (), state.terms)
    out, pos = [], 0
    for start, end in fields:
        value = data[start:end]
        result = translate(state.backend, value, history, (), state.terms) if value else value
        if ">" in visible(result):
            raise TranslationError("译文中出现了额外的 SG 标签结束符")
        out.extend((data[pos:start], result))
        pos = end
    return "".join(out) + data[pos:]


def _history_text(text):
    fields = list(_fields(text))
    if not fields:
        return text
    return "\n".join(text[a:b] for a,b in fields if a != b)


def _parse_batch(body):
    messages = body.get("messages")
    if isinstance(messages, list):
        for message in reversed(messages):
            if isinstance(message, dict) and message.get("role", "user") == "user":
                try:
                    rows = json.loads(message.get("content"))
                except (TypeError, ValueError):
                    break
                if isinstance(rows, list) and all(isinstance(row, str) for row in rows):
                    return rows
                break
    raise HTTPException(422, "最后一条 user 消息的 content 应为 JSON 编码的字符串数组")


@app.post("/v1/chat/completions")
def batch_translate(body: dict, request: Request):
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "请使用 application/json")
    rows = _parse_batch(body)
    state = request.app.state
    history = Window(state.history, state.mode, state.chars)
    results = []
    # Requests never share history. A story turn depends on the previous translation.
    width = 1 if state.mode == "smart" and state.history else state.workers
    for start in range(0, len(rows), width):
        group = rows[start:start + width]
        futures = [state.executor.submit(data_translate, state, row, history.for_text(row)) for row in group]
        for row, future in zip(group, futures):
            try:
                result = future.result()
                history.add(_history_text(row), _history_text(result))
            except TranslationError as exc:
                for pending in futures:
                    pending.cancel()
                detail = f"批次第 {len(results) + 1} 行翻译失败：{exc}"
                logging.warning(detail)
                raise HTTPException(502, detail) from None
            results.append(result)
    content = json.dumps(results, ensure_ascii=False)
    return {"choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}]}


@app.get("/")
def single_translate(text: str, request: Request):
    origin = request.headers.get("origin")
    if (request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}
            or (origin and origin != str(request.base_url).rstrip("/"))):
        raise HTTPException(403, "仅接受同源或本地客户端的请求")
    state = request.app.state
    try:
        return state.executor.submit(data_translate, state, text, ()).result()
    except TranslationError as exc:
        raise HTTPException(502, str(exc)) from None


@app.get("/health")
def health(request: Request):
    """仅检查本服务是否已启动，不触发上游推理。"""
    backend = request.app.state.backend
    kind = "http" if isinstance(backend, HTTPBackend) else "gguf"
    return {"status": "ok", "backend": kind, "prompt": backend.model_name}


if __name__ == "__main__":
    logging.basicConfig(filename="log.log", encoding="utf-8")
    uvicorn.run(app, host="127.0.0.1", port=port(), access_log=False)
