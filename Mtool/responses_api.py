"""Stateless Responses wire format shared by the MTool and Translator++ HTTP clients."""

import re


class ResponseError(ValueError):
    """Do not forward provider bodies or credentials."""


def request(chat):
    # Omit provider-specific sampling controls. Keep only explicit local conversation history.
    return {"input": chat["messages"], "model": chat["model"], "max_output_tokens": chat["max_tokens"],
            "stream": False, "store": False}


def translation(body):
    invalid = ResponseError("Responses 未返回完整的助手译文，请检查协议、模型 ID 与输出格式")
    if not isinstance(body, dict):
        raise invalid
    if body.get("status") == "incomplete":
        raise ResponseError("Responses 输出未完成，请检查模型状态及输出上限（含推理用量）")
    if body.get("status") != "completed" or body.get("error") is not None or not isinstance(body.get("output"), list):
        raise invalid
    text = None
    for item in body["output"]:
        if not isinstance(item, dict):
            raise invalid
        if item.get("type") == "reasoning":
            continue
        if (item.get("type") != "message" or item.get("role") != "assistant"
                or item.get("status", "completed") != "completed"):
            raise invalid
        if item.get("phase") == "commentary":
            continue
        if text is not None or not isinstance(item.get("content"), list):
            raise invalid
        parts = []
        for part in item["content"]:
            if (not isinstance(part, dict) or part.get("type") != "output_text"
                    or not isinstance(part.get("text"), str)):
                raise invalid
            parts.append(part["text"])
        text = "".join(parts)
    if not text or not text.strip() or re.search(r"</?think>|\0", text, re.I):
        raise invalid
    return text
