"""A single visible endpoint for batch translation, probes and Unity previews."""

from time import monotonic

from PySide6.QtWidgets import QLineEdit, QWidget

from Mtool.game_folder import read_json
from Mtool.local_profile import LocalProfile

from .connection import Connection, PROTOCOLS, TEMPLATES, address
from .documents import json_bytes
from .icons import VIOLET
from .widgets import (
    Elide,
    Page,
    box,
    button,
    checkbox,
    choice,
    divider,
    edit,
    field,
    grid,
    image_icon,
    label,
    menu_button,
    action,
    panel,
    restyle,
    row,
    scroll,
    spin,
)


class ModelsPage(Page):
    def __init__(self, app):
        super().__init__(app, "模型接口", "当前设置同时用于 RPG 翻译和 Unity 接入预览")
        self.importer = self.add_button("导入预设", self.import_preset, "upload")
        more, menu = menu_button("更多")
        action(menu, "设置助手分析模型…", lambda: app.guard(app.assistant.settings), "spark")
        action(menu, "填入 Sakura 14B 参数", lambda: app.guard(self.sakura_preset), "bolt")
        action(menu, "导出预设…", lambda: app.guard(self.export_preset), "download")
        action(menu, "重新载入本机默认值", lambda: app.guard(self.load_local), "refresh")
        action(menu, "清除本机默认值…", lambda: app.guard(self.clear_local), "trash")
        self.toolbar.addWidget(more)
        self.test = self.add_button("测试翻译", self.probe, "bolt", "soft")
        self.save = self.add_button("保存为默认", self.save_local, "save", "primary")
        self.loading = True
        container = QWidget()
        self.body.addWidget(scroll(container), 1)
        group = box(container, gap=16)
        main = row(gap=16)
        group.addLayout(main)

        server, form = panel(18, 12)
        main.addWidget(server, 6)
        form.addLayout(row(image_icon("model", VIOLET, 20), label("服务连接", "section"), None))
        self.host = edit("http://127.0.0.1:8080/v1")
        form.addLayout(field("接口地址", self.host))
        self.actual = Elide("", "hint")
        form.addWidget(self.actual)
        self.protocol, self.template = choice(PROTOCOLS), choice(TEMPLATES)
        form.addLayout(row(field("接口协议", self.protocol), field("提示模板", self.template), gap=12))

        self.model = choice()
        self.model.setEditable(True)
        self.model.lineEdit().setPlaceholderText("输入模型 ID，或读取模型列表")
        self.model.lineEdit().setMaxLength(512)
        self.model.setMaxVisibleItems(15)
        self.fetch = self.bind(button("获取列表", "refresh"), self.models)
        name = box(gap=6)
        name.addWidget(label("模型 ID", "field"))
        name.addLayout(row(self.model, self.fetch))
        form.addLayout(name)
        self.key = edit("无认证时留空")
        self.key.setEchoMode(QLineEdit.Password)
        form.addLayout(field("临时 API 密钥", self.key))
        self.use_key = checkbox("Unity 插件读取 SAKURA_API_KEY")
        form.addWidget(self.use_key)
        form.addWidget(
            label("密钥仅用于本次请求会话。Unity 游戏只从自身的环境变量读取密钥。", "hint", wrap=True)
        )
        form.addStretch(1)

        params, params_body = panel(18, 12)
        main.addWidget(params, 5)
        params_body.addLayout(row(image_icon("tune", VIOLET, 20), label("推理参数", "section"), None))
        self.temperature = spin(-0.05, 2, 0.1, decimal=True)
        self.top_p = spin(-0.05, 1, 0.3, decimal=True)
        for control in (self.temperature, self.top_p):
            control.setSpecialValueText("模板默认")
            control.setToolTip("降至最小值可使用模板默认值")
        self.workers = spin(1, 64, 1, " 路")
        self.timeout = spin(1, 120, 60, " 秒")
        self.tokens = spin(1, 1048576, 512)
        self.retries = spin(0, 9, 2, " 次")
        self.batch = spin(1, 64, 1, " 句")
        fields = grid()
        fields.addLayout(field("温度 · Temperature", self.temperature), 0, 0)
        fields.addLayout(field("核采样 · Top P", self.top_p), 0, 1)
        fields.addLayout(field("并发请求", self.workers), 1, 0)
        fields.addLayout(field("请求超时", self.timeout), 1, 1)
        fields.addLayout(field("输出上限 · Tokens", self.tokens), 2, 0, 1, 2)
        fields.setColumnStretch(0, 1)
        fields.setColumnStretch(1, 1)
        params_body.addLayout(fields)
        params_body.addWidget(divider())
        params_body.addWidget(label("RPG 批量翻译", "field"))
        params_body.addLayout(row(field("每次请求", self.batch), field("失败重试", self.retries), gap=14))
        self.sample_note = label("", "hint", wrap=True)
        params_body.addWidget(self.sample_note)
        params_body.addStretch(1)

        check, check_body = panel(18, 10)
        self.body.addWidget(check)
        self.result = label("使用固定短句「こんにちは」检查接口，不会发送游戏内容。", "hint", wrap=True)
        result_line = row(image_icon("link", VIOLET), label("连接测试", "section"), self.result, gap=12)
        result_line.setStretch(2, 1)
        check_body.addLayout(result_line)
        self.explanation = label(
            "更改即时生效。默认预设只保存地址、协议、模型、模板、温度和 Top P。", "hint", wrap=True
        )
        group.addWidget(self.explanation)
        group.addStretch(1)

        self.host.textChanged.connect(self.host_changed)
        self.protocol.currentIndexChanged.connect(self.protocol_changed)
        self.template.currentIndexChanged.connect(self.template_changed)
        self.model.currentTextChanged.connect(self.changed)
        self.key.textChanged.connect(self.changed)
        self.use_key.toggled.connect(self.changed)
        for widget in (
            self.temperature,
            self.top_p,
            self.workers,
            self.timeout,
            self.tokens,
            self.batch,
            self.retries,
        ):
            widget.valueChanged.connect(self.changed)
        self.set_connection(Connection())

    def sakura_preset(self):
        self.template.setCurrentIndex(self.template.findData("sakura:2.0beta1"))
        self.protocol.setCurrentIndex(self.protocol.findData("chat_completions"))
        self.model.setEditText("sakura-14b-qwen3-v2.0beta1")
        self.temperature.setValue(0.1)
        self.top_p.setValue(0.3)
        self.app.toast("已填入 Sakura 14B 参数，请核对服务地址后测试翻译")

    def template_changed(self, *_):
        if not self.loading:
            gal = self.template.currentData().startswith("galtransl")
            self.temperature.setValue(0.3 if gal else 0.1)
            self.top_p.setValue(0.8 if gal else 0.3)
            self.changed()

    def host_changed(self, *_):
        if not self.loading and self.key.text():
            self.key.clear()
            self.app.toast("地址已更改，临时密钥已清除")
        self.changed()

    def protocol_changed(self, *_):
        if not self.loading:
            try:
                self.host.setText(address(self.host.text(), self.protocol.currentData()))
            except ValueError:
                pass
            self.changed()

    def changed(self, *_):
        if self.loading:
            return
        conn = self.current()
        try:
            self.actual.setText("请求地址    " + conn.route)
        except ValueError:
            self.actual.setText("请填写有效的 HTTP(S) 地址")
        responses = conn.protocol == "responses"
        self.temperature.setDisabled(responses)
        self.top_p.setDisabled(responses)
        self.sample_note.setText(
            "Responses 不发送 Temperature 和 Top P。"
            if responses
            else "长剧情建议单并发、每次一句，减少上下文断开。"
        )
        self.report("使用固定短句「こんにちは」检查接口，不会发送游戏内容。")
        self.app.model_changed()

    def current(self):
        def sampling(field):
            return None if field.value() == field.minimum() else field.value()

        return Connection(
            endpoint=self.host.text().strip(),
            model=self.model.currentText().strip(),
            profile=self.template.currentData(),
            protocol=self.protocol.currentData(),
            temperature=sampling(self.temperature),
            top_p=sampling(self.top_p),
            key=self.key.text().strip(),
            timeout=self.timeout.value(),
            workers=self.workers.value(),
            limit=self.tokens.value(),
            retries=self.retries.value(),
            batch=self.batch.value(),
            use_key=self.use_key.isChecked(),
        )

    def set_connection(self, conn):
        self.loading = True
        self.host.setText(conn.endpoint)
        self.protocol.setCurrentIndex(self.protocol.findData(conn.protocol))
        self.template.setCurrentIndex(self.template.findData(conn.profile))
        self.model.clear()
        self.model.setEditText(conn.model)
        self.key.setText(conn.key)
        self.use_key.setChecked(conn.use_key)
        self.temperature.setValue(
            conn.temperature if conn.temperature is not None else self.temperature.minimum()
        )
        self.top_p.setValue(conn.top_p if conn.top_p is not None else self.top_p.minimum())
        for widget, value in (
            (self.workers, conn.workers),
            (self.timeout, conn.timeout),
            (self.tokens, conn.limit),
            (self.retries, conn.retries),
            (self.batch, conn.batch),
        ):
            widget.setValue(value)
        self.loading = False
        self.changed()

    def report(self, value, kind="hint"):
        restyle(self.result, kind)
        self.result.setText(value)

    def load_local(self):
        self.set_connection(Connection.local())
        self.app.toast("已载入本机默认设置" if self.model.currentText() else "本机尚未保存预设")

    def save_local(self):
        LocalProfile(action="save", profile=self.current().preset()).run()
        self.app.toast("已保存模型预设 · 不含密钥、游戏和运行参数")

    def clear_local(self):
        if self.app.confirm("清除默认预设", "仅清除本机默认模型预设，保留当前窗口中的参数。", "清除"):
            LocalProfile(action="clear").run()
            self.app.toast("已清除本机默认预设")

    def import_preset(self):
        path = self.app.pick("导入模型预设", "模型预设 (*.json)", preset=True)
        if path:
            self.set_connection(Connection.from_preset(read_json(path)[0]))
            self.app.toast("预设已载入本次会话，保存为默认后下次自动使用")

    def export_preset(self):
        self.app.write_output("模型预设.json", json_bytes(self.current().preset()))

    def probe(self):
        conn = self.current().validate()
        start = monotonic()

        def show(data):
            if self.current() != conn:
                return
            self.report(
                f"连接成功    {monotonic() - start:.1f} 秒    こんにちは  →  {data['translation']}", "good"
            )

        self.app.run("测试模型", lambda job: conn.probe(), show, on_error=lambda e: self.report(e, "danger"))
        self.report("等待模型返回试译结果…", "accent")

    def models(self):
        conn = self.current().validate(listing=True)

        def show(data):
            if self.current() != conn:
                return
            self.loading = True
            self.model.clear()
            ids = [x for x in data["models"] if len(x) <= 512 and x.isprintable()]
            self.model.addItems(ids)
            if conn.model in ids:
                self.model.setCurrentText(conn.model)
            self.loading = False
            self.changed()
            self.app.toast(f"获取到 {len(ids)} 个模型，请核对模型 ID")
            if len(ids) > 1 and self.isVisible():
                self.model.showPopup()

        self.app.run("读取模型列表", lambda job: conn.probe(True), show)
