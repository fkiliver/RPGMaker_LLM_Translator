"""One cancellable foreground operation at a time, without blocking Qt's event loop."""

from threading import Event
import time

from pydantic import ValidationError
from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from Mtool.context import Window
from Mtool.main import run_data
from Mtool.translator import translate_text, TranslationError


def message(error):
    # ValidationError may include raw input. Never echo request bodies or credentials.
    if isinstance(error, ValidationError):
        return "参数格式错误，请检查输入和数值范围。"
    if isinstance(error, InterruptedError):
        return "任务已停止。"
    if isinstance(error, PermissionError):
        return "访问被拒绝，请检查文件权限并关闭占用文件的程序。"
    if isinstance(error, FileNotFoundError):
        return "找不到文件，请检查路径后重试。"
    if isinstance(error, OSError):
        return "文件访问失败，请检查路径、磁盘空间和权限。"
    if isinstance(error, (ValueError, TranslationError)):
        return str(error)[:600] or "输入无效。"
    return f"操作未完成（{type(error).__name__}）。请检查文件与设置。"


class Events(QObject):
    ended = Signal(object, object)
    progress = Signal(int, int, int)
    results = Signal(object)
    notice = Signal(str)


class Job(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.events = Events()
        self.stop = Event()
        self.fn = fn

    @Slot()
    def run(self):
        try:
            result = self.fn(self)
        except Exception as error:
            self.events.ended.emit(None, message(error))
        else:
            self.events.ended.emit(result, None)


def translate_pending(doc, connection, deferred=()):
    # All snapshots are taken before run() starts. UI updates always run on the main thread.
    data = doc.data.copy()
    config = connection.config(doc.options, doc.speakers)
    same = {s for s in doc.checked if data[s] == s}
    bounds, keys = doc.boundaries, doc.keys
    pending = doc.counts["pending"] - len(deferred)

    def run(job):
        batch = []
        last = 0

        def progress(done, total, failures):
            nonlocal last
            if done == total or time.monotonic() - last > 0.10 or len(batch) >= 20:
                last = time.monotonic()
                if batch:
                    job.events.results.emit(batch.copy())
                    batch.clear()
                job.events.progress.emit(max(0, pending - (total - done)), pending, failures)

        try:
            failures = run_data(
                data,
                config,
                identical=same,
                boundaries=bounds,
                deferred=deferred,
                on_progress=progress,
                cancelled=job.stop.is_set,
                on_result=lambda src, value: batch.append((src, value, None)),
                on_error=lambda index, detail: batch.append((keys[index - 1], None, detail)),
            )
        finally:
            if batch:
                job.events.results.emit(batch.copy())
        return failures, job.stop.is_set()

    return run


def history(doc, source, config):
    window = Window.from_config(config)
    if not window.size:
        return window
    bounds, end = set(doc.boundaries), doc.index[source]
    start = end
    while start and doc.keys[start] not in bounds:
        start -= 1
    for i in range(start, end):
        key = doc.keys[i]
        window.add(key, None if doc.rows[key].errors else doc.data[key])
    return window


def translate_one(doc, source, config, cancel):
    selected = history(doc, source, config).for_text(source)
    return translate_text(source, config, selected, cancelled=cancel, selected_history=True)
