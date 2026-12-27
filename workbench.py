"""本地翻译工作台。一次保留一个内存任务，仅监听回环地址。"""

import argparse
import json
import multiprocessing
import os
import socket
import sys
import threading
import time
import uuid
import webbrowser
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
import uvicorn
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from Mtool import project_text, projects
from Mtool.context import Window
from Mtool.game_folder import GameFolder
from Mtool.game_picker import choose_game
from Mtool.glossary import Glossary
from Mtool.library import mixed_index, scan
from Mtool.local_profile import LocalProfile
from Mtool.main import build_config, run_data
from Mtool.translator import TranslationError, needs_translation, translate_text

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 1510
BRIDGE_PORT = 1500
ASSETS = {"index.html": "text/html", "app.js": "text/javascript", "review.js": "text/javascript",
          "projects.js": "text/javascript", "projects.css": "text/css",
          "model-profile.js": "text/javascript", "library.js": "text/javascript", "library.css": "text/css",
          "game-text.js": "text/javascript",
          "term-review.js": "text/javascript", "term-review.css": "text/css",
          "style.css": "text/css", "art.png": "image/png"}


class Options(BaseModel):
    """白名单配置，禁止页面提交文件名、启动命令或环境变量名。"""

    model_config = ConfigDict(extra="forbid")
    endpoint: str
    model: str
    api_protocol: Literal["chat_completions", "responses"] = "chat_completions"
    model_type: Literal["galtransl", "sakura", "sakura2"] = "galtransl"
    model_version: str = "4"
    api_key: SecretStr = SecretStr("")
    glossary: dict[str, str | list[str]] = Field(default_factory=dict, alias="dict")
    dict_mode: Literal["Full", "Partial"] = "Partial"
    timeout: int = Field(120, ge=1, le=3600)
    max_workers: int = Field(1, ge=1, le=64)
    context_size: int = Field(0, ge=0, le=1000)
    context_mode: Literal["all", "smart", "story"] = "all"
    context_chars: int = Field(1024, ge=16, le=32768)
    max_tokens: int = Field(512, ge=1)
    temperature: float | None = Field(None, ge=0, le=2)
    top_p: float | None = Field(None, ge=0, le=1)
    batch_size: int = Field(1, ge=1, le=64)
    retries: int = Field(2, ge=0, le=9)

    def settings(self):
        config = self.model_dump(by_alias=True)
        config["api_key"] = self.api_key.get_secret_value().strip()
        config["endpoint"] = self.endpoint.strip()
        config["model"] = self.model.strip()
        config["use_dict"] = bool(self.glossary)
        try:
            url = urlsplit(config["endpoint"])
            if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                    or url.fragment or "\\" in url.netloc or url.port == 0):
                raise ValueError
            if url.hostname in {HOST, "localhost", "::1", "0.0.0.0"} and url.port in {BRIDGE_PORT, PORT}:
                raise HTTPException(422, "请填写上游模型地址，不能指向本工作台或 Translator++ 服务")
        except ValueError:
            raise HTTPException(422, "请填写无内嵌凭据的完整 HTTP(S) 模型地址") from None
        if not config["model"] or any(ord(c) < 33 or ord(c) > 126 for c in config["api_key"]):
            raise HTTPException(422, "请检查模型名称和 API 密钥格式")
        try:
            Glossary.from_dict(self.glossary)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return config

    def mtool(self):
        try:
            return build_config(self.settings(), use_env=False)
        except ValueError:
            raise HTTPException(422, "模型或批次参数无效，请检查设置") from None


Speaker = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[^\x00\r\n]+$")]


class Trial(BaseModel):
    config: Options
    text: str = Field("こんにちは", min_length=1, max_length=4096)
    history: list[tuple[str, str]] = Field(default_factory=list, max_length=1000)
    speaker: Speaker | None = None


class HistoryPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    rows: list[tuple[str, str | None]] = Field(max_length=5000)
    speakers: dict[str, Speaker] = Field(default_factory=dict)
    context_size: int = Field(ge=0, le=1000)
    context_mode: Literal["all", "smart", "story"]
    glossary: dict[str, str | list[str]] = Field(default_factory=dict, alias="dict")
    context_chars: int = Field(ge=16, le=32768)


class ModelLookup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str
    api_key: SecretStr = SecretStr("")


class Task(BaseModel):
    config: Options
    binding: project_text.Revision | None = None
    data: dict[str, str | None] = Field(min_length=1)
    identical: set[str] = Field(default_factory=set)
    deferred: set[str] = Field(default_factory=set)
    boundaries: set[str] = Field(default_factory=set)
    speakers: dict[str, Speaker] = Field(default_factory=dict)
    source_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class Job:
    def __init__(self, data, identical=(), deferred=(), boundaries=(), speakers=None, source_id=None, binding=None):
        self.binding = binding
        self.id = uuid.uuid4().hex
        self.boundaries = frozenset(boundaries)
        self.speakers = speakers or {}
        self.source_id = source_id
        self.data = data
        self.identical = set(identical)
        self.deferred = frozenset(deferred)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.completed = self.failures = 0
        self.recent = deque(maxlen=10)
        self.errors = deque(maxlen=10)
        self.status = "running"

    def snapshot(self):
        with self.lock:
            state = dict(id=self.id, status=self.status, total=len(self.data) - len(self.deferred),
                         completed=self.completed, deferred=len(self.deferred),
                         failures=self.failures, recent=list(self.recent), errors=list(self.errors))
            if self.status == "error":
                state["detail"] = "任务意外中断，可导出已有结果后重试"
            if self.binding:
                state["binding"] = self.binding.describe()
                if self.binding.problem:
                    state["project_error"] = self.binding.problem
            return state

    def cancel(self):
        with self.lock:
            if self.status == "running":
                self.status = "stopping"
                self.stop.set()

    def progress(self, completed, total, failures):
        with self.lock:
            self.completed, self.failures = completed, failures

    def result(self, source, translation):
        with self.lock:
            self.data[source] = translation
            if source == translation:
                self.identical.add(source)
            self.recent.append({"source": source, "translation": translation})
        if self.binding:
            self.binding.record(source, translation)

    def checkpoint(self, with_state=False):
        # Copy only the mapping. Values are immutable strings or None.
        with self.lock:
            if with_state:
                snapshot = {"data": self.data.copy(), "identical": list(self.identical)}
                if self.boundaries:
                    snapshot["boundaries"] = list(self.boundaries)
                if self.speakers:
                    snapshot["speakers"] = self.speakers
                if self.source_id:
                    snapshot["source_id"] = self.source_id
                return snapshot
            return self.data.copy()

    def error(self, line, message):
        with self.lock:
            self.errors.append({"line": line, "message": message})

    def run(self, config):
        # Never publish a partially written document. Include skipped rows when the runner exits.
        working = self.data.copy()
        if self.speakers:
            config = {**config, "speakers": self.speakers}
        status = "error"
        try:
            run_data(working, config, identical=self.identical, deferred=self.deferred, boundaries=self.boundaries,
                     on_progress=self.progress, cancelled=self.stop.is_set,
                     on_result=self.result, on_error=self.error)
            status = "stopped" if self.stop.is_set() else "done"
        except Exception:
            status = "error"
        finally:
            if self.binding:
                self.binding.finish(self.failures)
            with self.lock:
                self.data = working
                self.status = status


def serve_bridge(listener, settings, glossary):
    """spawn 子进程独立导入 Translator++，避免修改工作台的环境和模块搜索路径。"""
    os.environ.pop("LLM_GGUF", None)
    os.environ.pop("LLM_DICT", None)
    os.environ.update(settings)
    sys.path.insert(0, str(ROOT / "Translator++"))
    import api

    # 大型词典直接交给子进程，避免超过操作系统对单个环境变量的长度限制。
    api.global_dicts = []
    for source, entry in glossary.items():
        fields = [entry] if isinstance(entry, str) else entry
        api.global_dicts.append({"src": source, "dst": fields[0], "info": fields[1] if len(fields) >= 2 else "",
                                 "lock": len(fields) == 3 and fields[2] == "lock"})

    server = uvicorn.Server(uvicorn.Config(api.app, host=HOST, port=int(settings["PORT"]), access_log=False))

    def watch_parent():
        multiprocessing.parent_process().join()
        server.should_exit = True

    threading.Thread(target=watch_parent, daemon=True).start()
    server.run(sockets=[listener])


class Bridge:
    def __init__(self, port=BRIDGE_PORT):
        self.port = port
        self.process = None
        self.lock = threading.RLock()

    @property
    def address(self):
        return f"http://{HOST}:{self.port}"

    def status(self):
        with self.lock:
            return {"running": self.process is not None and self.process.is_alive(),
                    "url": self.address + "/v1/chat/completions"}

    def stop(self):
        with self.lock:
            if self.process is not None:
                if self.process.is_alive():
                    self.process.terminate()
                    self.process.join(timeout=3)
                    if self.process.is_alive():
                        self.process.kill()
                self.process.join()
                self.process.close()
                self.process = None
            return self.status()

    def start(self, config):
        c = config.settings()
        prompt = c["model_type"]
        if prompt == "sakura" and c["model_version"].lower().removeprefix("v") in {"2", "2.0", "2.0beta1"}:
            prompt = "sakura2"
        settings = dict(LLM_PROMPT=prompt, LLM_ENDPOINT=c["endpoint"],
                        LLM_PROTOCOL=c["api_protocol"],
                        LLM_MODEL=c["model"], LLM_API_KEY=c["api_key"], LLM_TIMEOUT=str(c["timeout"]),
                        LLM_WORKERS=str(c["max_workers"]), LLM_HISTORY=str(c["context_size"]),
                        LLM_HISTORY_MODE=c["context_mode"], LLM_HISTORY_CHARS=str(c["context_chars"]),
                        LLM_DICT_MODE=c["dict_mode"], LLM_MAX_TOKENS=str(c["max_tokens"]),
                        LLM_TEMPERATURE="" if c["temperature"] is None else str(c["temperature"]),
                        LLM_TOP_P="" if c["top_p"] is None else str(c["top_p"]),
                        LLM_RETRIES=str(c["retries"]))
        with self.lock:
            if self.status()["running"]:
                raise HTTPException(409, "请先停止已运行的 Translator++ 服务")
            self.stop()
            # 父进程先独占端口，再把同一个套接字交给子进程，不能接管已有服务。
            with socket.socket() as listener:
                try:
                    listener.bind((HOST, self.port))
                except OSError:
                    raise HTTPException(409, f"端口 {self.port} 已被占用，请检查其他服务") from None
                self.port = listener.getsockname()[1]
                settings["PORT"] = str(self.port)
                child = multiprocessing.get_context("spawn").Process(
                    target=serve_bridge, args=(listener, settings, c["dict"]), daemon=True)
                child.start()
                self.process = child
            deadline = time.monotonic() + 60
            with httpx.Client(trust_env=False, timeout=0.5) as client:
                while child.is_alive() and time.monotonic() < deadline:
                    try:
                        if client.get(self.address + "/health").status_code == 200:
                            return self.status()
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.1)
            self.stop()
            raise HTTPException(503, "Translator++ 服务启动失败，请检查依赖与配置")


bridge = Bridge()
job_lock = threading.Lock()
current = None


@asynccontextmanager
async def lifespan(app):
    try:
        yield
    finally:
        if current:
            current.cancel()
        bridge.stop()


app = FastAPI(lifespan=lifespan, openapi_url=None)


@app.middleware("http")
async def local_only(request: Request, call_next):
    headers = request.headers
    host = headers.get("host")
    if host not in (f"{HOST}:{PORT}", f"localhost:{PORT}"):
        return JSONResponse({"detail": "请使用工作台本机地址"}, 403)
    if request.url.path.startswith("/api/"):
        if (headers.get("origin", f"http://{host}") != f"http://{host}"
                or headers.get("sec-fetch-site", "none") not in {"none", "same-origin"}):
            return JSONResponse({"detail": "仅允许工作台同源调用"}, 403)
        if request.method == "POST" and headers.get("content-type", "").split(";")[0].lower() != "application/json":
            return JSONResponse({"detail": "请使用 JSON 请求"}, 415)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
    return response


@app.exception_handler(RequestValidationError)
async def invalid(request, error):
    # 默认 422 响应可能带有整个输入对象，包括密钥、原文或词典。
    return JSONResponse({"detail": "请检查输入的 JSON、模型设置及参数范围"}, 422)


class GameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket: str
    index: int | None = Field(None, ge=0)


class PatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket: str
    data: dict[str, str | None]


class PickRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")
    startup: bool = False
    library: str | None = None
    index: int | None = Field(default=None, strict=True, ge=0)


folders = OrderedDict()
bindings = OrderedDict()
folder_lock = threading.Lock()
startup_game = None
library = None


@app.post("/api/game/library")
def select_library():
    global library
    try:
        path = choose_game(library=True)
        if not path:
            return None
        found = scan(path, "rpg")
        with folder_lock:
            library = found
        try:
            projects.remember(found)
            return found.describe()
        except ValueError as exc:
            return dict(found.describe(), project_error=str(exc))
    except (ValueError, OSError) as exc:
        raise HTTPException(
            422, str(exc) if isinstance(exc, ValueError) else "无法读取游戏库目录。"
        ) from None


@app.post("/api/game/select")
def select_game(body: PickRequest):
    # Only the native picker or an explicit command-line argument can grant access.
    try:
        if body.project is not None:
            if body.library is not None or body.index is not None or body.startup:
                raise HTTPException(422, "请只选择一个工程。")
            path = projects.resolve(body.project, "rpg")
        elif body.library is not None or body.index is not None:
            with folder_lock:
                if not library or body.startup:
                    raise HTTPException(409, "请重新扫描游戏库。")
                path = library.resolve(body.library, body.index)
        else:
            path = startup_game if body.startup else choose_game()
        if not path:
            return None
        folder = GameFolder(path)
        project_error = None
        try:
            folder.project = projects.register(
                folder.root, "rpg", folder.engine.replace("RPG Maker ", "")
            )
        except ValueError as exc:
            folder.project, project_error = None, str(exc)
        ticket = uuid.uuid4().hex
        with folder_lock:
            folders[ticket] = folder
            while len(folders) > 8:
                folders.popitem(last=False)
        return dict(
            ticket=ticket, project=folder.project, project_error=project_error, **folder.describe()
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except OSError:
        raise HTTPException(422, "无法访问所选游戏目录，请检查读取权限。") from None


def game_action(body, action):
    with folder_lock:
        folder = folders.get(body.ticket)
        if folder is None:
            raise HTTPException(409, "所选游戏已过期，请重新选择目录。")
        try:
            return action(folder)
        except (OSError, UnicodeError, RecursionError):
            raise HTTPException(422, "游戏文件不可读或格式无效，请检查目录。") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None


@app.post("/api/game/load")
def load_game(body: GameRequest):
    def load(folder):
        doc = folder.load(body.index)
        if getattr(folder, "project", None):
            attachment = project_text.bind(folder, doc, body.index, body.ticket)
            bindings[attachment.ticket] = attachment
            while len(bindings) > 6:
                bindings.popitem(last=False)
        return doc

    return game_action(body, load)


def project_action(action):
    try:
        return action()
    except projects.Conflict as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def bound(ticket):
    with folder_lock:
        if ticket not in bindings:
            raise HTTPException(409, "当前工程已过期。请先导出进度，再重新打开工程。")
        bindings.move_to_end(ticket)
        return bindings[ticket]


@app.post("/api/projects/list")
def list_projects():
    return project_action(lambda: projects.catalog("rpg"))


@app.post("/api/projects/edit")
def edit_project(body: projects.ProjectEdit):
    return project_action(lambda: projects.edit(body, "rpg"))


@app.post("/api/projects/save")
def save_project(body: project_text.Changes):
    return project_action(lambda: bound(body.ticket).save(body))


@app.post("/api/projects/previous")
def project_previous(body: project_text.Revision):
    return project_action(lambda: bound(body.ticket).previous())


@app.post("/api/game/export")
def export_game(body: PatchRequest):
    patch = game_action(body, lambda folder: folder.overlay(body.data))
    return Response(patch, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="translated-data.zip"'})


@app.post("/api/context")
def history_preview(body: HistoryPreview):
    """Project the selected history locally. No provider URL or API key is needed."""
    try:
        glossary = Glossary.from_dict(body.glossary)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    window = Window(body.context_size, body.context_mode, body.context_chars, glossary, body.speakers)
    for source, translation in body.rows:
        window.add(source, translation)
    return {"history": window.for_text(body.text)}


@app.post("/api/test")
def trial(body: Trial):
    if not needs_translation(body.text):
        raise HTTPException(422, "请用日文台词试译")
    try:
        config = body.config.mtool()
        if body.speaker:
            config["speakers"] = {body.text: body.speaker}
        return {"translation": translate_text(body.text, config, body.history, selected_history=True)}
    except TranslationError as error:
        raise HTTPException(502, str(error)) from None


@app.post("/api/model-default")
def model_default(body: LocalProfile):
    try:
        return body.run()
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@app.post("/api/models")
def models(body: ModelLookup):
    """On demand only. Restrict discovery to a sibling route, never follow redirects."""
    config = Options(endpoint=body.endpoint, model="lookup", api_key=body.api_key).settings()
    url = urlsplit(config["endpoint"])
    path = url.path.rstrip("/")
    suffix = next((s for s in ("/chat/completions", "/responses") if path.endswith(s)), None)
    if not suffix or url.query:
        raise HTTPException(422, "无法推断模型列表地址。请手工填写模型 ID")
    address = url._replace(path=path[:-len(suffix)] + "/models").geturl()
    headers = {"Authorization": "Bearer " + config["api_key"]} if config["api_key"] else {}
    try:
        with httpx.stream("GET", address, headers=headers, trust_env=False, timeout=8, follow_redirects=False) as response:
            if response.status_code != 200:
                raise HTTPException(502, f"读取模型列表时服务返回 HTTP {response.status_code}，可手工填写模型 ID")
            data = bytearray()
            for chunk in response.iter_bytes():
                if len(data) + len(chunk) > 2 * 1024 * 1024:
                    raise HTTPException(502, "模型列表过大，请手工填写模型 ID")
                data.extend(chunk)
        raw = json.loads(data)
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "无法读取模型列表，请检查服务地址，或手工填写模型 ID") from None
    if not isinstance(raw, dict) or not isinstance(raw.get("data"), list):
        raise HTTPException(502, "模型列表格式异常，请手工填写模型 ID")
    ids = [item.get("id") for item in raw["data"] if isinstance(item, dict)]
    valid = [name for name in ids if isinstance(name, str) and name.strip() and name.isprintable()]
    if not valid:
        raise HTTPException(502, "服务未列出可用模型，请先加载模型或手工填写 ID")
    return {"models": list(dict.fromkeys(valid))}


@app.post("/api/jobs")
def start(body: Task):
    global current
    config = body.config.mtool()
    if any(body.data.get(source) != source for source in body.identical):
        raise HTTPException(422, "保留原文标记与文件内容不符，请重新检查进度文件")
    for source in body.deferred:
        target = body.data.get(source)
        if (source not in body.data or source in body.identical or "\r" in source or "\n" in source or
                target and target.strip() and target != source):
            raise HTTPException(422, "暂缓分行与当前待译文本不一致，请重新选择。")
    with job_lock:
        if current and current.snapshot()["status"] in ("running", "stopping"):
            raise HTTPException(409, "已有任务正在运行，请等待或停止当前任务")
        if not body.boundaries.issubset(body.data):
            raise HTTPException(422, "剧情分段信息与原文不匹配")
        if not body.speakers.keys() <= body.data.keys():
            raise HTTPException(422, "说话人信息与原文不匹配")
        binding = None
        if body.binding:
            binding = bound(body.binding.ticket)
            project_action(lambda: binding.begin(body.binding.rev, body.data))
        current = Job(body.data, body.identical, body.deferred, body.boundaries,
                      body.speakers, body.source_id, binding)
        state = current.snapshot()
        threading.Thread(target=current.run, args=(config,), daemon=True).start()
        return state


@app.get("/api/jobs/current")
def latest():
    with job_lock:
        return current.snapshot() if current else None


def lookup(job_id):
    with job_lock:
        if not current or current.id != job_id:
            raise HTTPException(404, "任务已不存在")
        return current


@app.get("/api/jobs/{job_id}")
def status(job_id: str):
    return lookup(job_id).snapshot()


@app.post("/api/jobs/{job_id}/stop")
def stop(job_id: str):
    job = lookup(job_id)
    job.cancel()
    return job.snapshot()


@app.get("/api/jobs/{job_id}/result")
def result(job_id: str, with_state: bool = False):
    job = lookup(job_id)
    if job.snapshot()["status"] in ("running", "stopping"):
        raise HTTPException(409, "请等待任务结束后再导出")
    return JSONResponse(job.checkpoint(with_state))


@app.get("/api/jobs/{job_id}/checkpoint")
def checkpoint(job_id: str, with_state: bool = False):
    """A complete, resumable MTool map, including untranslated keys. Never contains settings."""
    return JSONResponse(lookup(job_id).checkpoint(with_state))


@app.get("/api/bridge")
def bridge_status():
    return bridge.status()


@app.post("/api/bridge/start")
def start_bridge(config: Options = Body(embed=True)):
    return bridge.start(config)


@app.post("/api/bridge/stop")
def stop_bridge():
    return bridge.stop()


@app.get("/")
def home():
    return asset("index.html")


@app.get("/{name}")
def asset(name: str):
    path = ROOT / "web" / name
    if name not in ASSETS or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type=ASSETS[name])


if __name__ == "__main__":
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(description="RPGMaker 翻译工作台")
    parser.add_argument("--no-browser", action="store_true", help="启动后不打开浏览器")
    parser.add_argument("--model-settings", action="store_true", help="直接打开模型接口页")
    parser.add_argument("--project-host", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--game", type=Path, help="在启动时识别此游戏目录，不修改游戏")
    parser.add_argument("--scan-library", type=Path, help="仅输出游戏库中两种引擎的相对路径 JSON，然后退出")
    parser.add_argument("target",nargs="?",type=Path,help="也可把游戏目录或程序拖到工作台图标")
    args = parser.parse_args()
    if args.project_host:
        from Mtool.project_host import serve
        serve()
        parser.exit()
    if args.scan_library is not None:
        try:
            print(json.dumps(mixed_index(args.scan_library), ensure_ascii=True))
        except (OSError, ValueError):
            parser.exit(2, "Cannot scan this directory.\n")
        parser.exit()
    startup_game = args.game or args.target
    if startup_game and startup_game.suffix.lower()==".exe" and startup_game.is_file():
        startup_game = startup_game.parent
    with socket.socket() as listener:
        try:
            listener.bind((HOST, PORT))
        except OSError as exc:
            import errno

            if exc.errno != errno.EADDRINUSE:
                raise
            # A second launch must never replace another game's unsaved work.
            listener.bind((HOST, 0))
            PORT = listener.getsockname()[1]
        url = f"http://{HOST}:{PORT}/" + ("#model" if args.model_settings else "")
        print(url, flush=True)
        if not args.no_browser:
            threading.Timer(0.6, webbrowser.open, args=(url,)).start()
        uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, access_log=False)).run(sockets=[listener])
