"""Optional local Translator++ API. No UI routes or automatically started listeners."""

import socket
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event, Thread
from time import monotonic, sleep
from urllib.parse import urlsplit

HOST = "127.0.0.1"


class TranslatorBridge:
    def __init__(self):
        self.server = self.thread = None
        self.summary = ""
        self.address = ""
        self.problem = False

    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def start(self, connection, port, *, terms, options):
        if self.running:
            raise ValueError("Translator++ 服务正在运行，请先停止。")
        config = connection.config({**options, "terms": terms}, {})
        url = urlsplit(connection.route)
        # Only load the API adapter after the user explicitly enables this optional integration.
        import uvicorn
        from fastapi import FastAPI
        from starlette.middleware.trustedhost import TrustedHostMiddleware
        from api import batch_translate, health, single_translate
        from llm import HTTPBackend

        listener = socket.socket()
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind((HOST, port))
        except OSError:
            listener.close()
            raise ValueError(f"无法使用本机端口 {port}，请检查是否已被占用。") from None
        port = listener.getsockname()[1]
        if url.hostname in (HOST, "localhost", "0.0.0.0", "::1") and url.port == port:
            listener.close()
            raise ValueError("模型地址不能指向 Translator++ 服务自身。")
        self.address = f"http://{HOST}:{port}/v1/chat/completions"
        self.summary = (
            f"{connection.model}   ·   {len(terms)} 个术语   ·   "
            f"{len(config['story_notes'])} 条剧情记忆   ·   {config['context_size']} 句上文"
        )
        self.problem = False
        self.cancel = Event()

        def run():
            try:
                with closing(listener):
                    settings = {
                        "LLM_MAX_TOKENS": connection.limit,
                        "LLM_RETRIES": connection.retries,
                        "LLM_TEMPERATURE": ""
                        if connection.temperature is None
                        else str(connection.temperature),
                        "LLM_TOP_P": "" if connection.top_p is None else str(connection.top_p),
                        "LLM_DICT_MODE": "Partial",
                        "story_notes": config["story_notes"],
                    }
                    backend = HTTPBackend(
                        config["model_type"],
                        connection.route,
                        connection.model,
                        connection.timeout,
                        connection.key,
                        connection.protocol,
                        options=settings,
                    )
                    with closing(backend), ThreadPoolExecutor(max_workers=connection.workers) as pool:
                        api = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
                        api.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])
                        api.post("/v1/chat/completions")(batch_translate)
                        api.get("/health")(health)
                        api.get("/")(single_translate)
                        state = api.state
                        state.history = config["context_size"]
                        state.chars = config["context_chars"]
                        state.mode = config["context_mode"]
                        state.terms = config["terms"]
                        state.workers = connection.workers
                        state.executor = pool
                        state.backend = backend
                        cfg = uvicorn.Config(
                            api,
                            host=HOST,
                            port=port,
                            access_log=False,
                            log_config=None,
                            loop="asyncio",
                            ws="none",
                            http="h11",
                            proxy_headers=False,
                            timeout_keep_alive=2,
                            lifespan="off",
                        )
                        self.server = uvicorn.Server(cfg)
                        if not self.cancel.is_set():
                            self.server.run(sockets=[listener])
            except (Exception, SystemExit):
                self.problem = True

        self.server = None
        self.thread = Thread(target=run, name="TranslatorPlus", daemon=True)
        self.thread.start()
        deadline = monotonic() + 30
        while self.running and monotonic() < deadline:
            if self.server and self.server.started:
                return self.address
            sleep(0.025)
        self.stop()
        raise ValueError("本机 Translator++ 服务未启动，请检查端口和模型设置。")

    def stop(self):
        if self.thread:
            self.cancel.set()
        if self.server:
            self.server.should_exit = True
        if self.thread and self.thread.is_alive():
            self.thread.join()
        self.thread = self.server = None
        self.address = self.summary = ""
