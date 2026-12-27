"""Snapshots for game-bound text. Freestanding JSON files stay in the browser."""

import threading
import time
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from . import projects
from .glossary import Glossary
from .story_notes import validate_notes


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terms: dict[str, str | list[str]]
    story_notes: Annotated[dict[str, str], BeforeValidator(validate_notes)] = Field(default_factory=dict)
    context_mode: Literal["all", "smart", "story"]
    context_size: int = Field(ge=0, le=1000)
    context_chars: int = Field(ge=16, le=32768)
    line_limit: int = Field(ge=0, le=1000)


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket: str
    rev: int = Field(ge=0)


class Changes(Revision):
    changes: list[tuple[str, str | None, bool]]
    total: int = Field(ge=0)
    done: int = Field(ge=0)
    alerts: int = Field(ge=0)
    options: Settings | None = None
    exported: bool = False
    failures: int = Field(0, ge=0)


class Binding:
    """Keep the source and input revision server-side. Only changed rows reach SQLite."""

    def __init__(self, project, slot, stamp, doc, folder_ticket):
        self.key = project["id"], slot, stamp
        self.folder_ticket = folder_ticket
        self.ticket = uuid.uuid4().hex
        self.lock = threading.Lock()
        self.original = doc["data"].copy()
        saved = projects.read(*self.key)
        self.rev = saved["rev"]
        same = []
        for source, old, target, checked in saved["edits"]:
            if source not in self.original or self.original[source] != old:
                raise ValueError("工程与原文不匹配，请重新检查源文件。")
            doc["data"][source] = target
            if checked and source == target:
                same.append(source)
        self.project = project
        previous = projects.prior_version(*self.key)
        self.options = previous["options"] if previous and not self.rev else saved["options"]
        if "story_notes" in self.options:
            self.options["story_notes"] = validate_notes(self.options["story_notes"])
        self.total = self.done = self.alerts = 0
        self.running = False
        doc["binding"] = self.describe()
        doc["options"] = self.options
        doc["identical"] = same
        doc["has_previous"] = previous is not None

    def describe(self):
        return {
            "ticket": self.ticket,
            "rev": self.rev,
            "project": self.project,
            "folder": self.folder_ticket,
            "slot": self.key[1],
        }

    def previous(self):
        # Only offer translations for matching sources. Review.memory checks structure and locks.
        return {
            src: value
            for src, _, value, _ in projects.read(*self.key, previous=True)["edits"]
            if src in self.original and value
        }

    def _check(self, rev):
        if rev != self.rev or self.running:
            raise projects.Conflict(
                "进度已变化或正在批量翻译。请保留当前副本，等待任务完成或重新打开工程。"
            )

    def save(self, body):
        with self.lock:
            self._check(body.rev)
            # First save of a new source version inherits its own project's options.
            options = self.options if not self.rev and self.options else None
            if body.options:
                Glossary.from_dict(body.options.terms)
                options = body.options.model_dump(exclude_unset=True)
                # Older web clients omit the field. An explicit {} still clears it.
                if "story_notes" not in options and "story_notes" in self.options:
                    options["story_notes"] = self.options["story_notes"].copy()
            if body.total > len(self.original):
                raise ValueError("工程条数与来源不一致。")
            rows = []
            for key, value, same in body.changes:
                if key not in self.original or (same and key != value):
                    raise ValueError("请重新核对工程来源。")
                rows.append((key, self.original[key], value, same))
            result = projects.save(
                *self.key,
                self.rev,
                rows,
                done=body.done,
                total=body.total,
                alerts=body.alerts,
                failures=body.failures,
                exported=body.exported,
                options=options,
            )
            self.rev = result["rev"]
            self.project = result["project"]
            self.total, self.done, self.alerts = body.total, body.done, body.alerts
            if options is not None:
                self.options = options
            return result

    def begin(self, version, data):
        with self.lock:
            self._check(version)
            if self.original.keys() != data.keys() or not self.rev:
                raise ValueError("工程来源已改变，请重新打开。")
            # Catch a second workbench's edits before starting an expensive model job.
            state = projects.read(*self.key)
            if state["rev"] != version:
                raise projects.Conflict("另一窗口已保存更新的进度，请先重新打开工程。")
            self.running = True
            self.queue = []
            self.last = 0
            self.problem = None

    def record(self, source, target):
        with self.lock:
            if self.problem:
                return
            self.queue.append((source, self.original[source], target, target == source))
            self.done = min(self.done + 1, self.total)
            if len(self.queue) >= 12 or time.monotonic() - self.last >= 2:
                self._flush(0)

    def _flush(self, failures):
        if self.problem:
            return
        try:
            saved = projects.save(
                *self.key,
                self.rev,
                self.queue,
                done=self.done,
                total=self.total,
                alerts=self.alerts,
                failures=failures,
            )
            self.rev, self.project = saved["rev"], saved["project"]
            self.queue.clear()
            self.last = time.monotonic()
        except ValueError as error:
            self.problem = str(error)
            self.queue.clear()

    def finish(self, failures):
        with self.lock:
            self._flush(failures)
            self.running = False


def bind(folder, doc, index, ticket):
    slot = "native" if doc["native"] else folder.manual[index].relative_to(folder.root).as_posix()
    stamp = doc.get("source_id") or doc["manual_id"]
    return Binding(folder.project, slot, stamp, doc, ticket)
