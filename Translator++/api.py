"""Translator++ 的本地 Chat Completions 批量翻译服务。"""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing
import json
import logging
import os
import re

from fastapi import FastAPI, HTTPException, Request
import uvicorn

from llm import HTTPBackend, TranslationError, create_backend, read_dictionary, translate, worker_count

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
    if state.history < 0:
        raise ValueError("LLM_HISTORY 不可为负数")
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
_SG = re.compile(r"<SG[^:>]*(?::(?P<value>[^>]*))?>")


def data_translate(state, data, history):
    """SG 格式只翻译值，保留标签名、冒号及标签外的文本。"""
    def run(text):
        return translate(state.backend, text, history, (), state.terms)

    def replace(match):
        value = match["value"]
        if not value:
            return match.group()
        result = run(value)
        if ">" in result:
            raise TranslationError("译文中出现了额外的 SG 标签结束符")
        return match.group()[:-len(value) - 1] + result + ">"

    if _SG.search(data):
        return _SG.sub(replace, data)
    return run(data)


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
    history = deque(maxlen=state.history)
    results = []
    # 一组任务共享已完成组的真实译文，后续请求不会读到本批内容。
    for start in range(0, len(rows), state.workers):
        group = rows[start:start + state.workers]
        context = tuple(history)
        futures = [state.executor.submit(data_translate, state, row, context) for row in group]
        for row, future in zip(group, futures):
            try:
                result = future.result()
            except TranslationError as exc:
                for pending in futures:
                    pending.cancel()
                detail = f"批次第 {len(results) + 1} 行翻译失败：{exc}"
                logging.warning(detail)
                raise HTTPException(502, detail) from None
            results.append(result)
            if result != row:
                history.append((row, result))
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
