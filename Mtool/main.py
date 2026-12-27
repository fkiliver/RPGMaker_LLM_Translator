"""MTool CLI and in-memory runner for the local workbench."""

import csv
import json
import math
import os
import re
import sys
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from urllib.parse import urlsplit

from tqdm import tqdm

if __package__:
    from .context import Window, boundary, story
    from .glossary import Glossary
    from .story_notes import validate_notes
    from .task_file import Rows, TaskFile, atomic_write
    from .translator import TranslationError, needs_translation, translate_batch, translate_text as translate_text
else:
    from context import Window, boundary, story
    from glossary import Glossary
    from story_notes import validate_notes
    from task_file import Rows, TaskFile, atomic_write
    from translator import TranslationError, needs_translation, translate_batch, translate_text as translate_text


DEFAULTS = {
    "task_list": ["ManualTransFile.json"],
    "endpoint": ["http://127.0.0.1:8080/v1/chat/completions"],
    "model": "galtransl",
    "api_protocol": "chat_completions",
    "model_type": "galtransl",
    "model_version": "4",
    "use_dict": False,
    "dict": {},
    "dict_mode": "Partial",
    "story_notes": {},
    "save_frequency": 100,
    "max_workers": 1,
    "context_size": 0,
    "context_mode": "all",
    "context_chars": 1024,
    "max_tokens": 512,
    "temperature": None,
    "top_p": None,
    "timeout": 120,
    "retries": 2,
    "batch_size": 1,
}


def build_config(settings, use_env=True):
    if not isinstance(settings, dict):
        raise ValueError("需要 JSON 配置对象")
    config = {**DEFAULTS, **settings}
    config["trust_env"] = use_env
    if use_env:
        for key, field, convert in (
            ("LLM_ENDPOINT", "endpoint", str), ("LLM_MODEL", "model", str),
            ("LLM_PROTOCOL", "api_protocol", str),
            ("LLM_API_KEY", "api_key", str), ("LLM_TIMEOUT", "timeout", float),
            ("LLM_TEMPERATURE", "temperature", float), ("LLM_TOP_P", "top_p", float),
            ("LLM_WORKERS", "max_workers", int), ("LLM_HISTORY", "context_size", int),
            ("LLM_HISTORY_MODE", "context_mode", str), ("LLM_HISTORY_CHARS", "context_chars", int),
        ):
            if os.getenv(key):
                config[field] = convert(os.environ[key])
        if os.getenv("LLM_PROMPT"):
            config["model_type"] = os.environ["LLM_PROMPT"]
            config["model_version"] = {"sakura": "1.0", "sakura2": "2.0beta1"}.get(
                config["model_type"].lower(), "4"
            )

    if config["api_protocol"] not in ("chat_completions", "responses"):
        raise ValueError("api_protocol 应为 chat_completions 或 responses")
    family = str(config["model_type"]).strip().lower()
    config["model_type"] = {"sgaltransl": "galtransl", "sakura32b": "sakura"}.get(family, family)
    if config["model_type"] not in ("galtransl", "sakura", "sakura2"):
        raise ValueError("model_type 应为 galtransl、sakura 或 sakura2")
    if not isinstance(config["model"], str) or not config["model"].strip():
        raise ValueError("请配置模型名称 model")
    if isinstance(config["endpoint"], str):
        config["endpoint"] = [config["endpoint"]]
    if not isinstance(config["endpoint"], list) or not config["endpoint"]:
        raise ValueError("请配置 endpoint 列表")
    for url in config["endpoint"]:
        parts = urlsplit(url) if isinstance(url, str) else None
        if (not parts or parts.scheme not in ("http", "https") or not parts.hostname
                or parts.username is not None or parts.fragment or "\\" in parts.netloc or parts.port == 0):
            raise ValueError("endpoint 必须是无内嵌凭据的完整 HTTP(S) 地址")
    key = config.get("api_key", "")
    if not isinstance(key, str) or any(not 33 <= ord(ch) <= 126 for ch in key):
        raise ValueError("请检查 API 密钥格式")
    for name, minimum, maximum in (
        ("max_workers", 1, 64), ("batch_size", 1, 64), ("retries", 0, 10),
        ("context_size", 0, 1000), ("save_frequency", 1, sys.maxsize),
        ("context_chars", 16, 32768),
        ("max_tokens", 1, sys.maxsize),
    ):
        value = config[name]
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"{name} 取值范围为 {minimum} 到 {maximum}")
    timeout = config["timeout"]
    for key, upper in (("temperature", 2), ("top_p", 1)):
        value = config[key]
        if value is not None and (type(value) not in (int, float) or not 0 <= value <= upper):
            raise ValueError(f"{key} 应为 0 到 {upper} 之间的数值")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout 必须为正数")
    if str(config["dict_mode"]).lower() not in ("partial", "full"):
        raise ValueError("dict_mode 应为 Partial 或 Full")
    if config["context_mode"] not in ("all","smart","story"):
        raise ValueError("context_mode 应为 all、smart 或 story")
    config["story_notes"] = validate_notes(config["story_notes"])
    config["terms"] = Glossary.from_dict(config["dict"] if config["use_dict"] else {})
    return config


def load_config():
    path = Path("config.json")
    if not path.exists():
        atomic_write(path, json.dumps(DEFAULTS, ensure_ascii=False, indent=4).encode("utf-8"))
    settings = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(settings, dict):
        settings.pop("api_key", None)  # CLI credentials are environment-only.
    return build_config(settings)


def _batches(rows, indices, size, smart=False, breaks=(), speakers=(), *, notes=False):
    batch = []
    previous_story = None
    for i in indices:
        source = rows.sources[i]
        multiline = "\r" in source or "\n" in source
        separate = multiline or (smart or notes) and boundary(source)
        current_story = (source in speakers or story(source)) if smart and not separate else None
        if batch and (source in breaks or separate or i != batch[-1] + 1 or len(batch) == size or
                      smart and current_story != previous_story):
            yield batch
            batch = []
        if separate:
            yield [i]
        else:
            batch.append(i)
        previous_story = current_story
    if batch:
        yield batch


def _run(rows, config, on_progress=None, cancelled=lambda: False, on_result=None, on_error=None, *,
         deferred=(), boundaries=()):
    """Keep at most one batch per worker in flight. Only this thread commits results."""
    total = len(rows.sources)
    workers = config["max_workers"]
    history_size = config["context_size"]
    # With history, partition by source position (not completion order). Without it
    # all workers pull from one iterator, so even a single long line won't stall them.
    lanes = workers if history_size else 1
    width = max(1, math.ceil(total / lanes))
    todo = [[] for _ in range(lanes)]
    smart = history_size > 0 and config["context_mode"] in ("smart", "story")
    breaks = frozenset(boundaries)  # independent scenes must not share a request even without history
    windows = [Window.from_config(config) for _ in todo]
    cursors = [i * width for i in range(lanes)]
    lane = 0
    dirty = 0
    for i, source in enumerate(rows.sources):
        # Smart mode never cuts a conversation at an arbitrary worker partition.
        if smart:
            if (source in breaks or boundary(source)) and i // width > lane:
                lane = i // width
                cursors[lane] = i
        else:
            lane = i // width
        # A deferred single line is still pending in every checkpoint. Only
        # omit it from this run's queue, without changing row indices or history.
        if rows.done(i) or source in deferred:
            continue
        if needs_translation(source):
            todo[lane].append(i)
        elif rows.targets[i] != source:
            rows.record(i, source)
            dirty += 1

    # Deferred rows still appear in checkpoints, but are outside this run's progress.
    active = total - len(deferred)
    completed = active - sum(map(len, todo))
    failures = 0
    if on_progress:
        on_progress(completed, active, failures)
    speakers = config.get("speakers", ()) if config["context_mode"] == "story" else ()
    # A shared reference belongs to just one scene even when dialogue history is disabled.
    notes = bool(config.get("story_notes"))
    streams = [_batches(rows, indices, config["batch_size"], smart, breaks, speakers, notes=notes)
               for indices in todo]
    pending = {}
    request_no = 0

    def submit(lane):
        nonlocal request_no
        if cancelled():
            return
        batch = next(streams[lane], None)
        if not batch:
            return
        window = windows[lane]
        if history_size:
            for i in range(cursors[lane], batch[0]):
                if rows.sources[i] in breaks:
                    window = windows[lane] = Window.from_config(config)
                window.add(rows.sources[i], rows.targets[i] if rows.done(i) else None)
            if rows.sources[batch[0]] in breaks:
                window = windows[lane] = Window.from_config(config)
            cursors[lane] = batch[0]
        texts = [rows.sources[i] for i in batch]
        # Share no mutable history with a worker. Each line selects its own turn snapshot.
        history = window.copy() if history_size else window
        api_idx = request_no % len(config["endpoint"])
        request_no += 1
        future = executor.submit(translate_batch, texts, config, history, api_idx, cancelled)
        pending[future] = (lane, batch)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        try:
            for worker in range(workers):
                submit(worker % lanes)
            while pending:
                ready, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in ready:
                    lane, batch = pending.pop(future)
                    for i, result in zip(batch, future.result()):
                        if isinstance(result, TranslationError):
                            if cancelled():
                                continue
                            failures += 1
                            if on_error:
                                on_error(i + 1, str(result))
                        else:
                            rows.record(i, result)
                            dirty += 1
                            if on_result:
                                on_result(rows.sources[i], result)
                        completed += 1
                    if dirty >= config["save_frequency"]:
                        dirty = 0
                        rows.save()
                    if on_progress:
                        on_progress(completed, active, failures)
                    submit(lane)
        finally:
            if dirty:
                rows.save()
    return failures


def run_task(path, config, **callbacks):
    return _run(TaskFile(path), config, **callbacks)


def run_data(data, config, *, identical=(), **callbacks):
    """Translate a source -> target dict in place, without file I/O."""
    rows = Rows(data)
    confirmed = set(identical)
    rows.identical.update(i for i, source in enumerate(rows.sources)
                          if source in confirmed and rows.targets[i] == source)
    return _run(rows, config, **callbacks)


def main(dev=False):
    config = load_config()
    tasks = config["task_list"]
    if not isinstance(tasks, list) or not tasks or not all(isinstance(t, str) for t in tasks):
        raise ValueError("请在 config.json 中设置 task_list 文件名列表")
    failed = False
    for path in tasks:
        with tqdm(desc=path, unit="行") as bar:
            def progress(completed, total, errors):
                bar.total = total
                bar.update(completed - bar.n)

            def debug(source, target):
                if not re.search(r"[\u4e00-\u9fff]", target):
                    with open("english_translations.log", "a", encoding="utf-8") as out:
                        out.write(f"{path} 原文: {source}, 翻译: {target}\n")

            try:
                count = run_task(
                    path, config, on_progress=progress, on_result=debug if dev else None,
                    on_error=lambda line, error: tqdm.write(f"{path} 第 {line} 行失败：{error}"),
                )
                if count:
                    tqdm.write(f"{path} 保留了 {count} 条未完成项，修正后可重新运行。")
                    failed = True
            except (ValueError, OSError, csv.Error) as exc:
                tqdm.write(f"{path} 处理失败：{exc}")
                failed = True
    return int(failed)


def cli(dev=False, argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if args in (["-h"], ["--help"], ["/?"]):
        print("用法  main.exe  或  python main.py")
        print("从当前目录读取 config.json 的 task_list，处理 MTool JSON 或 CSV。")
        print("首次运行生成默认配置。处理前请备份任务文件，译文将写回原文件。")
        print("模型密钥可通过环境变量 LLM_API_KEY 提供。")
        return 0
    if args:
        print("无法识别的参数。请使用 --help 查看用法。", file=sys.stderr)
        return 2
    try:
        return main(dev)
    except (ValueError, OSError) as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("翻译中断，可重新运行以继续。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(cli())
