"""Explicit external-client integration, separate from the workbench's own native UI."""

from PySide6.QtWidgets import QApplication, QWidget

from .bridge import TranslatorBridge
from .documents import BASE
from .icons import VIOLET
from .widgets import (
    Elide,
    Page,
    box,
    button,
    checkbox,
    divider,
    edit,
    field,
    image_icon,
    label,
    panel,
    row,
    scroll,
    spin,
)


class BridgePage(Page):
    def __init__(self, app):
        super().__init__(app, "Translator++", "给外部翻译工具提供本机接口，日常游戏翻译无需开启")
        self.bridge = TranslatorBridge()
        self.add_button("模型接口", lambda: app.go("model"), "model")
        self.start_button = self.add_button("启动服务", self.start, "play", "primary")
        self.stop_button = self.add_button("停止服务", self.stop, "stop", "danger")
        self.stop_button.hide()
        content = QWidget()
        self.body.addWidget(scroll(content), 1)
        body = box(content, 16)
        server, form = panel(19, 15)
        body.addWidget(server)
        self.state = label("未启动", "tag")
        form.addLayout(row(image_icon("link", VIOLET), label("本机接口", "section"), None, self.state))
        self.port = spin(1024, 65535, 1500)
        self.port.setFixedWidth(122)
        self.port.valueChanged.connect(self.sync)
        self.endpoint = edit()
        self.endpoint.setReadOnly(True)
        self.copy = self.bind(button("复制地址", "copy"), self.copy_url)
        form.addLayout(row(field("端口", self.port), field("Chat Completions 地址", self.endpoint), gap=15))
        form.addLayout(row(self.copy, None))
        form.addWidget(divider())
        self.use_project = checkbox("使用当前工程的词表、剧情记忆和上文设置")
        self.use_project.toggled.connect(self.sync)
        form.addWidget(self.use_project)
        self.origin = Elide("", "hint")
        self.info = Elide("", "field")
        form.addWidget(self.origin)
        form.addWidget(self.info)
        help_box, help_layout = panel(19, 12)
        body.addWidget(help_box)
        help_layout.addWidget(label("连接方式", "section"))
        help_layout.addWidget(
            label("启动后复制上方地址，在 Translator++ 中使用支持 JSON 字符串数组的翻译脚本。", wrap=True)
        )
        help_layout.addWidget(
            label(
                "只监听 127.0.0.1。运行期间本机程序可请求翻译。模型、密钥、词表和剧情记忆均采用启动时的设置。"
                "切换工程或修改设置后，请重启服务以应用更改。关闭工作台会一并停止服务。",
                "hint",
                wrap=True,
            )
        )
        body.addStretch()

    def sync(self, *_):
        running = self.bridge.running
        ws = self.app.ws
        self.port.setDisabled(running)
        self.use_project.setEnabled(bool(ws) and not running)
        self.stop_button.setVisible(running)
        self.start_button.setVisible(not running)
        self.app.bridge_badge.setVisible(running)
        self.app.fit_top()
        self.state.setText("运行中" if running else "未启动")
        self.endpoint.setText(
            self.bridge.address if running else f"http://127.0.0.1:{self.port.value()}/v1/chat/completions"
        )
        if running:
            self.info.setText(self.bridge.summary)
            self.origin.setText(self.source)
        else:
            use = bool(ws and self.use_project.isChecked())
            self.origin.setText("使用工程 · " + ws.name if use else "独立会话 · 不传递工程词表或剧情记忆")
            self.info.setText(self.app.connection().model or "请先选择模型")

    def copy_url(self):
        QApplication.clipboard().setText(self.endpoint.text())
        self.app.toast("已复制本机接口地址")

    def start(self):
        conn = self.app.valid_connection()
        ws = self.app.ws if self.use_project.isChecked() else None
        terms = dict(ws.active_terms) if ws else {}
        options = BASE.copy()
        if ws and ws.unity:
            options.update(
                context_size=ws.policy["HistorySize"],
                context_chars=ws.policy["HistoryChars"],
                context_mode={"Story": "story", "Smart": "smart", "Dialogue": "all"}[
                    ws.policy["HistoryMode"]
                ],
            )
        elif ws:
            options.update({k: ws.document.options[k] for k in BASE})
        if ws:
            options["story_notes"] = dict(ws.notes)
        self.source = self.origin.text()
        port = self.port.value()
        self.app.run(
            "启动 Translator++",
            lambda _: self.bridge.start(conn, port, terms=terms, options=options),
            lambda _: self.sync(),
            on_error=lambda _: self.sync(),
        )

    def stop(self, close=False):
        def finish(_):
            self.sync()
            if close:
                self.app.close()

        self.app.run("停止 Translator++", lambda _: self.bridge.stop(), finish)
