"""The only model configuration in the workbench. Secrets stay in memory."""

from dataclasses import dataclass, field
import re

from Mtool.local_profile import LocalProfile, _valid
from Mtool.main import build_config
from desktop.probe import Probe
from desktop.settings import validate_endpoint

TEMPLATES = {
    "sakura:2.0beta1": "Sakura 2.0 beta 1",
    "sakura:1.0": "Sakura 1.0",
    "galtransl:4": "GalTransl 4",
    "galtransl:3.8": "GalTransl 3.8",
    "galtransl:3.7": "GalTransl 3.7",
}
PROTOCOLS = {"chat_completions": "Chat Completions", "responses": "Responses"}


def model_contains_key(model: str, *keys: str) -> bool:
    """Match short local placeholders only when they occupy the entire model ID."""
    return any(key and (key == model.strip() or len(key) >= 8 and key in model) for key in keys)


def address(url, protocol):
    url = url.strip()
    target = "/v1/responses" if protocol == "responses" else "/v1/chat/completions"
    parts = validate_endpoint(url)
    if parts.query or "?" in url or "#" in url:
        raise ValueError("请使用不带查询参数和密钥的接口地址。")
    if parts.path.rstrip("/") in ("", "/v1", "/v1/chat/completions", "/v1/responses"):
        return f"{parts.scheme}://{parts.netloc}{target}"
    return url


@dataclass(frozen=True)
class Connection:
    endpoint: str = "http://127.0.0.1:8080/v1"
    model: str = ""
    profile: str = "sakura:2.0beta1"
    protocol: str = "chat_completions"
    temperature: float | None = 0.1
    top_p: float | None = 0.3
    key: str = field(default="", repr=False)
    timeout: int = 60
    workers: int = 1
    limit: int = 512
    batch: int = 1
    retries: int = 2
    use_key: bool = False

    @property
    def route(self):
        return address(self.endpoint, self.protocol)

    @property
    def api(self):
        return "Responses" if self.protocol == "responses" else "ChatCompletions"

    def validate(self, listing=False, *, other_key=""):
        if self.profile not in TEMPLATES or self.protocol not in PROTOCOLS:
            raise ValueError("请检查接口协议与提示模板。")
        if not listing and not self.model.strip():
            raise ValueError("请在「模型接口」填写模型 ID，或从服务获取模型列表。")
        if model_contains_key(self.model, self.key, other_key):
            raise ValueError("模型 ID 中含有接口密钥，请检查输入。")
        if (
            len(self.model) > 512
            or re.search(r"[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]", self.model)
            or len(self.route) > 1024
            or not self.route.isascii()
        ):
            raise ValueError("模型 ID 或接口地址格式无效。")
        if any(not 33 <= ord(c) <= 126 for c in self.key):
            raise ValueError("请检查临时密钥的格式。")
        if (
            self.temperature is not None
            and not 0 <= self.temperature <= 2
            or self.top_p is not None
            and not 0 <= self.top_p <= 1
        ):
            raise ValueError("温度应为 0 到 2，Top P 应为 0 到 1。")
        return self

    def preset(self):
        self.validate()
        doc = dict(
            version=2,
            endpoint=self.route,
            model=self.model.strip(),
            profile=self.profile,
            protocol=self.protocol,
            temperature=self.temperature,
            top_p=self.top_p,
        )
        if not _valid(doc):
            raise ValueError("只有标准 /v1 接口能保存为预设。自定义网关可在本次会话中使用。")
        return doc

    @classmethod
    def from_preset(cls, doc):
        if not _valid(doc):
            raise ValueError("预设格式不受支持。请导入版本 1 或 2 的模型预设。")
        return cls(
            **{k: v for k, v in doc.items() if k != "version"},
            **({"temperature": None, "top_p": None} if doc["version"] == 1 else {}),
        )

    @classmethod
    def local(cls):
        doc = LocalProfile(action="read").run()
        return cls.from_preset(doc) if doc else cls()

    def probe(self, listing=False):
        self.validate(listing)
        result = Probe(
            endpoint=self.route,
            model=self.model,
            protocol=self.api,
            key=self.key,
            profile=self.profile,
            timeout=self.timeout,
            limit=self.limit,
            temperature=self.temperature,
            top_p=self.top_p,
        ).run(listing)
        if listing and self.key:
            result["models"] = [
                name
                for name in result["models"]
                if isinstance(name, str) and not model_contains_key(name, self.key)
            ]
            if not result["models"]:
                raise ValueError("服务未返回有效的模型 ID，请手动填写。")
        return result

    def config(self, options, speakers):
        self.validate()
        family, version = self.profile.split(":")
        if family == "sakura" and version.startswith("2"):
            family = "sakura2"
        return build_config(
            dict(
                endpoint=self.route,
                model=self.model,
                api_key=self.key,
                api_protocol=self.protocol,
                model_type=family,
                model_version=version,
                temperature=self.temperature,
                top_p=self.top_p,
                timeout=self.timeout,
                max_workers=self.workers,
                max_tokens=self.limit,
                retries=self.retries,
                batch_size=self.batch,
                context_mode=options["context_mode"],
                context_size=options["context_size"],
                context_chars=options["context_chars"],
                speakers=speakers,
                dict=options["terms"],
                story_notes=options.get("story_notes", {}),
                use_dict=bool(options["terms"]),
            ),
            use_env=False,
        )

    def plugin(self):
        self.validate()
        family, version = self.profile.split(":")
        return dict(
            ModelName="Sakura" if family == "sakura" else "GalTransl",
            ModelVersion=version,
            Endpoint=self.route,
            ApiProtocol=self.api,
            ApiModel=self.model,
            UseApiKey=str(self.use_key),
            MaxConcurrency=str(self.workers),
            RequestTimeoutSeconds=str(self.timeout),
            StaticMaxTokens=str(self.limit),
            TemperatureOverride="" if self.temperature is None else str(self.temperature),
            TopPOverride="" if self.top_p is None else str(self.top_p),
        )
