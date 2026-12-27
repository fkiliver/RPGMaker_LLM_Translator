"""Translator++ 的本地 Chat Completions 批量翻译服务。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing
import json
import logging
import os
import re

from fastapi import FastAPI, HTTPException, Request
import uvicorn

from llm import (HTTPBackend, TranslationError, create_backend, outer_spans,
                 read_dictionary, request_lines, translate, worker_count)
from Mtool.context import Window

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
    state.mode = os.getenv("LLM_HISTORY_MODE", "all")
    state.chars = int(os.getenv("LLM_HISTORY_CHARS", "1024"))
    if not 0 <= state.history <= 1000 or state.mode not in ("all", "smart", "story") or not 16 <= state.chars <= 32768:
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


def _surface(text):
    # Preserve offsets into the original string, including CRLF, while hiding game syntax.
    chars = list(text)
    for start, end, kind in outer_spans(text):
        if kind != "break":
            chars[start:end] = [" "] * (end - start)
    return "".join(chars)


def _fields(data):
    if "<SG" not in data:
        return
    surface = _surface(data)
    pos = 0
    while (start := surface.find("<SG", pos)) >= 0:
        header = _SG.match(surface, start)
        if not header:
            raise TranslationError("SG 标签头未闭合，请检查原文")
        pos = header.end()
        if header[0].endswith(">"):
            yield pos - 1, pos - 1
            continue
        end = surface.find(">", pos)
        if end < 0 or surface.find("<SG", pos, end) >= 0:
            raise TranslationError("SG 标签嵌套或未闭合，请检查原文")
        yield pos, end
        pos = end + 1


def _valid_field(text):
    return not re.search(r"<SG|>", _surface(text))


def _valid_plain(text):
    return "<SG" not in text or "<SG" not in _surface(text)


def data_translate(state, data, window):
    # Parse the entire row before sending any of it. SG names and wrapper text never enter history.
    fields = list(_fields(data))
    valid = _valid_field if fields else _valid_plain
    smart = window.size and window.smart
    out, updates, pos = [], [], 0
    for start, end in fields or [(0, len(data))]:
        out.append(data[pos:start])
        pos = end
        if fields and start == end:
            continue  # An empty field or flag is not a scene break.
        value = data[start:end]
        parts = request_lines(value, state.backend) if smart else [(value, "", None)]
        for source, ending, note_source in parts:
            result = translate(state.backend, source, window.for_text(source), (), state.terms,
                               valid=valid, note_source=note_source)
            out.extend((result, ending))
            if smart:
                window.add(source, result)
            elif window.size:
                updates.append((source, result))
    return "".join(out) + data[pos:], updates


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
    history = Window(state.history, state.mode, state.chars, state.terms)
    results = []
    # Requests never share history. A story turn depends on the previous translation.
    width = 1 if history.smart and state.history else state.workers
    for start in range(0, len(rows), width):
        group = rows[start:start + width]
        # Serial dialogue owns its window. Parallel workers see a frozen group snapshot.
        snapshot = history if history.smart else history.copy()
        futures = [state.executor.submit(data_translate, state, row, snapshot) for row in group]
        for future in futures:
            try:
                result, updates = future.result()
                for source, target in updates:
                    history.add(source, target)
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
        history = Window(state.history, state.mode, state.chars, state.terms)
        result, _ = state.executor.submit(data_translate, state, text, history).result()
        return result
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
