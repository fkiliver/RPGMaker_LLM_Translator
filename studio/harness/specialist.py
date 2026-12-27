"""Suggest Chinese names with a translation-only model, once per source batch."""

from dataclasses import replace

from Mtool import translator
from Mtool.game_text import needs_translation, signature

from ..connection import Connection
from . import mining
from .types import Line, Proposal

MAX_NAMES = 12


def names(proposals):
    """The only sendable data for the translation-only path, before the per-call cap."""
    return [
        p.source
        for p in proposals
        if not p.target and not signature(p.source) and needs_translation(p.source)
    ]


def extract(
    lines: list[Line],
    terms: dict,
    connection: Connection,
    *,
    cancelled=lambda: False,
    progress=lambda msg: None,
    instruction="",
) -> list[Proposal]:
    """Only isolated names are sent. Untranslated candidates stay available for review."""

    def check():
        if cancelled():
            raise InterruptedError("已停止术语提取。")

    check()
    if instruction.strip():
        progress("专用翻译模板不支持补充指令，本批已忽略该指令。")
    proposals = mining.local(lines, terms)
    check()
    pending = names(proposals)
    if not pending:
        progress("本批没有待补的日文专名，未调用翻译模型。")
        return proposals
    batch = pending[:MAX_NAMES]
    if len(pending) > MAX_NAMES:
        progress(f"本批只翻译前 {MAX_NAMES} 个候选，另有 {len(pending) - MAX_NAMES} 个译名待人工补充。")

    # No dialogue, project comments, speakers, other terms or history belong
    # in an isolated name request. Connection.config also disables environment overrides.
    options = {"context_mode": "all", "context_size": 0, "context_chars": 16, "terms": {}}
    config = replace(connection, workers=1, batch=len(batch), retries=0).config(options, {})
    check()
    progress(f"正在翻译候选术语 · {len(batch)} 个")
    try:
        # translate_batch can retry malformed batches one line at a time. Use
        # the existing one-shot transport and validator to keep a hard one-call budget.
        results = translator._request(batch, config, (), 0, cancelled)
    except translator.InvalidOutput:
        check()
        progress("候选译名格式、行数、数字或控制符校验失败，本批保留待补原名。")
        return proposals
    except translator.TranslationError:
        check()
        raise ValueError("专用翻译模型请求失败，请检查模型接口、协议与输出上限。") from None
    check()
    if not isinstance(results, list) or len(results) != len(batch):
        progress("候选译名行数不符，本批保留待补原名。")
        return proposals
    # Revalidate names, numeric sequences and glossary conflicts before returning.
    result = mining.translated(proposals, terms, dict(zip(batch, results, strict=True)))
    failed = sum(not p.target and p.source in batch for p in result)
    if failed:
        progress(f"有 {failed} 个译名未通过专名校验，已保留原名待补。")
    return result
