"""A window's analysis connection. Only an explicit save writes a keyless preset."""

import json
from dataclasses import dataclass, replace
from time import monotonic
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QThreadPool, Slot
from PySide6.QtWidgets import QComboBox, QDialog, QLineEdit, QWidget

from Mtool.local_profile import _link, _location
from Mtool.task_file import atomic_write, unique_keys

from .connection import PROTOCOLS, Connection, address, model_contains_key
from .icons import VIOLET, icon
from .jobs import Job
from .widgets import (
    Elide,
    Segment,
    blocked,
    box,
    button,
    choice,
    edit,
    field,
    image_icon,
    label,
    panel,
    restyle,
    row,
    scroll,
    spin,
)

_MODES = {
    "auto": "自动兼容",
    "on": "强制开启",
    "off": "仅用提示词",
}
_HINTS = {
    "auto": "依次尝试 JSON 对象、JSON Schema 和提示词。",
    "on": "要求接口支持 JSON 对象或 JSON Schema。",
    "off": "不发送格式参数，仍会检查返回的 JSON。",
}
_REASONING = {
    "default": "服务默认",
    "none": "关闭 · none",
    "low": "低 · low",
    "medium": "中 · medium",
    "high": "高 · high",
}
_READY = "仅用「こんにちは」测试 JSON 分析，不发送工程内容。"


def _path():
    path = _location().with_name("analyst-profile.json")
    if _link(path.parent) or _link(path):
        raise ValueError("分析设置不能保存在链接路径中。")
    return path


@dataclass(frozen=True)
class _Settings:
    custom: Connection | None = None
    structured: str = "auto"
    reasoning: str = "default"

    def save(self):
        data = None
        if self.custom is not None:
            conn = self.custom
            # preset() only permits canonical /v1 routes. Never persist a gateway path.
            try:
                endpoint = conn.preset()["endpoint"]
            except ValueError:
                raise ValueError("仅标准 /v1 地址可保存。自定义网关请选「仅本次使用」。") from None
            data = {
                "endpoint": endpoint,
                "model": conn.model,
                "protocol": conn.protocol,
                "temperature": conn.temperature,
                "top_p": conn.top_p,
                "timeout": conn.timeout,
                "limit": conn.limit,
            }
        doc = {
            "version": 1,
            "structured": self.structured,
            "reasoning": self.reasoning,
            "connection": data,
        }
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, json.dumps(doc, ensure_ascii=False, allow_nan=False, indent=2).encode())

    @classmethod
    def load(cls):
        path = _path()
        if not path.exists():
            return cls()
        if not path.is_file() or path.stat().st_size > 16384:
            raise ValueError
        doc = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
        if isinstance(doc, dict):
            doc.setdefault("reasoning", "default")
        if (
            not isinstance(doc, dict)
            or set(doc) != {"version", "structured", "reasoning", "connection"}
            or type(doc["version"]) is not int
            or doc["version"] != 1
            or doc["structured"] not in _MODES
            or doc["reasoning"] not in _REASONING
        ):
            raise ValueError
        data = doc["connection"]
        if data is None:
            return cls(None, doc["structured"], doc["reasoning"])
        if isinstance(data, dict):
            # Earlier independent profiles intentionally omitted this parameter.
            data.setdefault("top_p", None)
        if (
            not isinstance(data, dict)
            or set(data) != {"endpoint", "model", "protocol", "temperature", "top_p", "timeout", "limit"}
            or not all(isinstance(data[k], str) for k in ("endpoint", "model", "protocol"))
            or any(
                data[k] is not None and type(data[k]) not in (float, int) for k in ("temperature", "top_p")
            )
            or type(data["timeout"]) is not int
            or not 1 <= data["timeout"] <= 120
            or type(data["limit"]) is not int
            or not 1 <= data["limit"] <= 1048576
        ):
            raise ValueError
        conn = Connection(**data)
        conn.preset()
        return cls(conn, doc["structured"], doc["reasoning"])


def _name(conn, other_key=""):
    if model_contains_key(conn.model, conn.key, other_key):
        return "请检查模型 ID"
    model = " ".join(conn.model.split()).replace("<", "‹").replace(">", "›")
    return (model[:39] + "…" if len(model) > 40 else model) or "未填写模型 ID"


class Analyst:
    """Hold one analysis selection per Studio window. No project or translation state is mutated."""

    def __init__(self, parent=None):
        self._parent = parent
        self._warning = ""
        try:
            self._settings = _Settings.load()
        except (OSError, ValueError, TypeError, RecursionError):
            self._settings = _Settings()
            self._warning = "未能读取分析设置，已恢复跟随翻译模型。请核对后重新保存。"

    @property
    def follow(self) -> bool:
        return self._settings.custom is None

    @property
    def structured(self) -> str:
        return self._settings.structured

    @property
    def reasoning(self) -> str:
        return self._settings.reasoning

    def connection(self, base: Connection) -> Connection:
        custom = self._settings.custom
        # A stored profile may predate a change to the translation key. Do not
        # expose the matching ID to callers or fall back to a different endpoint.
        if custom and model_contains_key(custom.model, base.key):
            return replace(custom, model="")
        return custom or base

    def description(self, base: Connection) -> str:
        mode = "跟随翻译" if self.follow else "独立分析"
        return f"{mode} · {_name(self._settings.custom or base, base.key)}"

    def edit(self, base: Connection) -> bool:
        dialog = _Dialog(self._parent, base, self._settings, self._warning)
        try:
            if dialog.exec() != QDialog.Accepted:
                return False
            self._settings = dialog.selected
            self._warning = ""
            return True
        finally:
            dialog.deleteLater()


def _probe(conn, settings, listing, cancelled):
    """Worker entry point. No references to controls or project state."""
    if cancelled():
        raise InterruptedError
    if listing:
        try:
            names = conn.probe(listing=True)["models"]
        except (ValueError, OSError, KeyError, TypeError):
            raise ValueError("获取失败，请检查地址和密钥。自定义网关请直接填写模型 ID。") from None
        ids = [
            name
            for name in names
            if isinstance(name, str)
            and name.strip()
            and len(name) <= 512
            and name.isprintable()
            and (not conn.key or conn.key not in name)
        ]
        if not ids:
            raise ValueError("服务未返回有效的模型 ID，请手动填写。")
        return ids

    from .harness.provider import Provider, ProviderError

    start = monotonic()
    try:
        provider = Provider(
            conn, cancelled=cancelled, structured=settings.structured, reasoning=settings.reasoning
        )
        answer = provider(
            "probe",
            "判断 text 是否为问候语。仅返回 JSON 对象，唯一字段 greeting 的值为布尔值。",
            {"text": "こんにちは"},
        )
    except ProviderError:
        raise
    except ValueError:
        raise ValueError("分析测试失败，请检查服务、模型 ID 和接口协议。") from None
    if not isinstance(answer, dict) or set(answer) != {"greeting"} or answer["greeting"] is not True:
        raise ValueError("未按要求返回问候语判断。请选用能遵循指令并输出 JSON 的通用模型。")
    format_name = {
        "json_object": "JSON 对象",
        "json_schema": "JSON Schema",
        "off": "仅用提示词",
    }.get(getattr(provider, "format_mode", None), "JSON")
    return f"测试通过 · {monotonic() - start:.1f} 秒 · 已识别问候语（{format_name}）"


class _Dialog(QDialog):
    def __init__(self, parent, base, settings, warning=""):
        super().__init__(parent)
        self.base = base
        self.selected = settings
        self.pending = None
        self.setObjectName("canvas")
        self.setWindowTitle("分析模型设置")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        root = box(self, gap=12, margins=18)
        self.source = Segment({"follow": "跟随翻译", "custom": "独立模型"})
        self.source.select("custom" if settings.custom else "follow")
        root.addLayout(row(image_icon("model", VIOLET, 21), label("分析模型", "headline"), None, self.source))
        container = QWidget()
        self.area = scroll(container)
        root.addWidget(self.area, 1)
        body = box(container, gap=10)
        self.reuse = button(
            "沿用翻译地址", "link", "mini", "复制「模型接口」的标准地址和协议，保留独立模型 ID，不复制密钥"
        )
        self.reuse.clicked.connect(self._reuse_address)
        intro = label("用 Sakura 或 GalTransl 翻译时，可选 Gemma 等通用模型分析。", "hint", wrap=True)
        tip = row(intro, self.reuse)
        tip.setStretch(0, 1)
        body.addLayout(tip)
        self.shared, summary = panel(14, 7)
        body.addWidget(self.shared)
        other_key = settings.custom.key if settings.custom else ""
        summary.addLayout(row(label("翻译模型", "field"), Elide(_name(base, other_key), "accent")))
        summary.addWidget(
            label(
                "沿用「模型接口」的地址、密钥和推理参数。更换翻译模型后，分析模型也会随之更换。",
                "hint",
                wrap=True,
            )
        )
        self.custom, form = panel(14, 11)
        body.addWidget(self.custom)
        self._fields(form, settings.custom or Connection(limit=4096, timeout=120))
        self.mode = choice(_MODES)
        self.mode.setCurrentIndex(self.mode.findData(settings.structured))
        self.mode.setAccessibleName("JSON 模式")
        self.reasoning = choice(_REASONING)
        self.reasoning.setCurrentIndex(self.reasoning.findData(settings.reasoning))
        self.reasoning.setAccessibleName("推理强度")
        self.mode_hint = label("", "hint", wrap=True)
        body.addLayout(
            row(label("JSON 模式", "field"), self.mode, 6, label("推理强度", "field"), self.reasoning)
        )
        body.addWidget(self.mode_hint)
        body.addStretch()

        self.test = button("测试分析", "bolt", "soft")
        self.result = label(_READY, "hint", wrap=True)
        check = row(self.test, self.result, gap=12)
        check.setStretch(1, 1)
        root.addLayout(check)
        self.cancel = button("取消")
        self.apply = button("仅本次使用", tip="仅在当前工作台窗口使用，不改动本机默认设置")
        self.save = button("保存并使用", "save", "primary", "保存为本机默认分析设置，不含密钥")
        root.addLayout(row(self.cancel, None, self.apply, self.save))
        self.cancel.clicked.connect(self.reject)
        self.apply.clicked.connect(lambda: self._choose(False))
        self.save.clicked.connect(lambda: self._choose(True))
        self.test.clicked.connect(self._test)
        self.fetch.clicked.connect(lambda: self._start(True))
        self.source.changed.connect(self._switch)
        self.mode.currentIndexChanged.connect(self._changed)
        self.reasoning.currentIndexChanged.connect(self._changed)
        self._switch()
        if warning:
            self._report(warning, "danger")

    def _fields(self, form, conn):
        self.host = edit("http://127.0.0.1:8080/v1")
        self.host.setText(conn.endpoint)
        self.host.setCursorPosition(0)
        self.protocol = choice(PROTOCOLS)
        self.protocol.setMinimumWidth(182)
        self.protocol.setCurrentIndex(self.protocol.findData(conn.protocol))
        service = row(field("接口地址", self.host), field("接口协议", self.protocol), gap=10)
        service.setStretch(0, 1)
        form.addLayout(service)
        self.model = choice()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.model.setMaxVisibleItems(12)
        self.model.setAccessibleName("分析模型 ID")
        self.model.lineEdit().setPlaceholderText("输入通用模型 ID，或从服务获取")
        self.model.lineEdit().setMaxLength(512)
        if not model_contains_key(conn.model, conn.key, self.base.key):
            self.model.setEditText(conn.model)
        self.fetch = button("获取列表", "refresh")
        model_row = box(gap=6)
        model_row.addWidget(label("模型 ID", "field"))
        model_row.addLayout(row(self.model, self.fetch))
        form.addLayout(model_row)
        self.key = edit("无需认证时留空，密钥仅在当前窗口有效")
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setText(conn.key)
        form.addLayout(field("临时 API 密钥", self.key))
        self.temperature = spin(-0.05, 2, 0.1, decimal=True)
        self.top_p = spin(-0.05, 1, 0.3, decimal=True)
        for control, value in ((self.temperature, conn.temperature), (self.top_p, conn.top_p)):
            control.setSpecialValueText("服务默认")
            control.setToolTip("调至最小值可选「服务默认」，请求时省略该参数")
            control.setValue(value if value is not None else control.minimum())
        self.timeout = spin(1, 120, conn.timeout, " 秒")
        self.tokens = spin(1, 1048576, conn.limit)
        self.tokens.setToolTip("输出上限以 Token 为单位")
        form.addLayout(
            row(
                field("温度", self.temperature),
                field("Top P", self.top_p),
                field("请求超时", self.timeout),
                field("输出上限", self.tokens),
                gap=8,
            )
        )
        self.note = label("", "hint", wrap=True)
        form.addWidget(self.note)
        self.host.textChanged.connect(self._address_changed)
        self.key.textChanged.connect(self._changed)
        self.protocol.currentIndexChanged.connect(self._protocol_changed)
        self.model.currentTextChanged.connect(self._changed)
        for widget in (self.temperature, self.top_p, self.timeout, self.tokens):
            widget.setMinimumWidth(94)
            widget.valueChanged.connect(self._changed)

    def _switch(self):
        custom = self.source.value == "custom"
        self.reuse.setVisible(custom)
        self.custom.setVisible(custom)
        self.shared.setVisible(not custom)
        self._changed()
        screen = self.screen().availableGeometry()
        self.resize(min(586, screen.width() - 40), min(622 if custom else 358, screen.height() - 80))
        if self.isVisible():
            self.move(self.x(), min(self.y(), screen.bottom() - self.height() - 48))
        self.area.verticalScrollBar().setValue(0)

    def _reuse_address(self):
        # Validate only the two copied fields. Neither model IDs nor credentials cross over.
        base = Connection(endpoint=self.base.endpoint.strip(), protocol=self.base.protocol)
        try:
            base.validate(listing=True)
            if urlsplit(base.route).path not in ("/v1/chat/completions", "/v1/responses"):
                raise ValueError
        except ValueError:
            self._report("只能沿用标准 /v1 地址。自定义网关请手动填写并选「仅本次使用」。", "danger")
            return
        had_key = bool(self.key.text())
        with blocked(self.protocol):
            self.protocol.setCurrentIndex(self.protocol.findData(base.protocol))
        self.host.setText(base.endpoint)
        self.host.setCursorPosition(0)
        self._changed()
        note = "原分析密钥已清除，请按需重新填写。" if had_key and not self.key.text() else "未复制密钥。"
        self._report("已沿用翻译地址和协议，" + note, "accent")

    def _protocol_changed(self):
        host = self.host.text().strip()
        if host.rstrip("/").endswith(("/v1/chat/completions", "/v1/responses")):
            try:
                endpoint = address(host, self.protocol.currentData())
            except ValueError:
                pass
            else:
                with blocked(self.host):
                    self.host.setText(endpoint)
        self._changed()

    def _address_changed(self):
        had_key = bool(self.key.text())
        self.key.setText("")
        with blocked(self.model):
            model = self.model.currentText()
            self.model.clear()
            self.model.setEditText(model)
        self._changed()
        if had_key:
            self._report("接口地址已更改，临时密钥已清除。", "accent")

    def _changed(self):
        self._stop()
        responses = self.protocol.currentData() == "responses"
        self.temperature.setDisabled(responses)
        self.top_p.setDisabled(responses)
        self.note.setText(
            "Responses 不发送温度和 Top P。临时密钥不会写入本机设置。"
            if responses
            else "采样参数调至最小值可选「服务默认」。密钥和自定义网关路径不会保存。"
        )
        reasoning_hint = (
            "若模型只返回思考过程，可试着关闭推理。"
            if self.reasoning.currentData() == "default"
            else "接口不支持推理设置时，请改回「服务默认」。"
        )
        self.mode_hint.setText(_HINTS[self.mode.currentData()] + reasoning_hint)
        self._report(_READY)

    def _settings(self, listing=False):
        conn = None
        if self.source.value == "custom":

            def sampling(control):
                return None if control.value() == control.minimum() else control.value()

            conn = Connection(
                endpoint=self.host.text().strip(),
                model=self.model.currentText().strip(),
                protocol=self.protocol.currentData(),
                key=self.key.text().strip(),
                temperature=sampling(self.temperature),
                top_p=sampling(self.top_p),
                timeout=self.timeout.value(),
                limit=self.tokens.value(),
            )
            if not listing and not conn.model:
                raise ValueError("请填写分析模型 ID，或点击「获取列表」选择模型。")
            conn.validate(listing=listing, other_key=self.base.key)
        elif model_contains_key(self.base.model, self.base.key, self.key.text().strip()):
            raise ValueError("模型 ID 中含有接口密钥，请检查输入。")
        return _Settings(conn, self.mode.currentData(), self.reasoning.currentData())

    def _choose(self, persist):
        try:
            settings = self._settings()
            if persist:
                settings.save()
        except ValueError as exc:
            self._report(str(exc), "danger")
            return
        except OSError:
            self._report("无法保存分析设置，请检查目录权限，或选「仅本次使用」。", "danger")
            return
        self.selected = settings
        self.accept()

    def _report(self, text, kind="hint"):
        restyle(self.result, kind)
        self.result.setText(text)

    def _test(self):
        if self.pending:
            self._stop()
            self._report("已停止等待，后续结果将被忽略。")
        else:
            self._start(False)

    def _start(self, listing):
        try:
            settings = self._settings(listing)
            conn = settings.custom or self.base.validate(listing=listing)
        except ValueError as exc:
            self._report(str(exc), "danger")
            return
        self._report("正在获取模型列表…" if listing else "正在测试问候语判断…", "accent")
        self.test.setText("停止等待")
        self.test.setIcon(icon("stop", VIOLET, gutter=True))
        self.fetch.setDisabled(True)
        self.pending = Job(lambda job: _probe(conn, settings, listing, job.stop.is_set))
        self.pending.events.ended.connect(self._complete, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(self.pending)

    def _stop(self):
        if self.pending:
            self.pending.stop.set()
            self.pending = None
            self.test.setText("测试分析")
            self.test.setIcon(icon("bolt", VIOLET, gutter=True))
            self.fetch.setEnabled(True)

    @Slot(object, object)
    def _complete(self, data, error):
        if not self.pending or self.sender() is not self.pending.events:
            return
        self._stop()
        if error:
            self._report(error, "danger")
        elif isinstance(data, list):
            # Filter the translation key on the UI thread. The independent model
            # worker never needs a copy of that credential.
            data = [name for name in data if not model_contains_key(name, self.base.key)]
            if not data:
                self._report("服务未返回有效的模型 ID，请手动填写。", "danger")
                return
            current = self.model.currentText()
            with blocked(self.model):
                self.model.clear()
                self.model.addItems(data)
                if current:
                    self.model.setCurrentText(current)
            self._report(f"获取到 {len(data)} 个模型，选定模型 ID 后可测试分析。", "good")
            if len(data) > 1 and self.isVisible():
                self.model.showPopup()
        else:
            self._report(data, "good")

    def done(self, result):
        self._stop()
        super().done(result)
