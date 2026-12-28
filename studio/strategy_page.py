"""Project-specific context, safeguards and game-specific settings."""

from PySide6.QtWidgets import QWidget

from .icons import VIOLET
from .widgets import (
    Page,
    box,
    button,
    checkbox,
    choice,
    divider,
    field,
    grid,
    image_icon,
    label,
    memo,
    options,
    panel,
    row,
    scroll,
    spin,
)

COMPONENTS = {
    "preserve": "沿用现有组件配置",
    "core": "常用组件 · UGUI / TMP / UI Toolkit / NGUI / FairyGUI",
    "text": "扩展组件 · 增加 3D TextMesh",
    "imgui": "旧式界面 · 再启用 IMGUI",
}
BUTTONS = {
    "StartButton|StartImage": "开始游戏",
    "ContinueButton|ContinueImage": "继续游戏",
    "ContinueButton|ContinueNoImage": "暂无存档",
    "OptionButton|OptionImage": "设置",
    "EndButton|EndImage": "退出游戏",
}


def button_map(text):
    rules = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        raw, separator, target = line.partition("=")
        key = "|".join(s.strip() for s in raw.split("|"))
        if not separator or key in rules:
            raise ValueError("图片按钮映射缺少等号或重复，请按“按钮名|图片名=译文”填写。")
        rules[key] = target.strip()
    return rules


def button_lines(mapping):
    return "\n".join(f"{key}={value}" for key, value in mapping.items())


class StrategyPage(Page):
    def __init__(self, app):
        super().__init__(app, "翻译策略", "仅作用于当前工程")
        self.loading, self.edited = True, False
        self.add_button("剧情记忆", lambda: app.assistant.notes(), "book")
        self.add_button("长剧情推荐值", self.story, "bolt")
        self.reset = self.add_button("还原", lambda: self.bind_workspace(self.app.ws), "undo")
        self.save = self.add_button("保存策略", self.apply, "save", "primary")
        content = QWidget()
        self.body.addWidget(scroll(content), 1)
        main = box(content, gap=15)
        top = row(gap=15)
        main.addLayout(top)
        context, form = panel(18, 13)
        top.addWidget(context, 5)
        form.addLayout(row(image_icon("history", VIOLET), label("剧情上下文", "section"), None))
        self.mode = choice()
        self.history_count = spin(0, 1000, 8, " 句")
        self.chars = spin(16, 32768, 2048, " 字")
        self.timeout = spin(1, 3600, 120, " 秒")
        self.line_limit = spin(0, 1000, 0, " 字")
        self.line_limit.setSpecialValueText("不限制")
        form.addLayout(field("上文选择", self.mode))
        form.addLayout(row(field("对白历史", self.history_count), field("原译合计上限", self.chars), gap=12))
        self.dynamic = label("参考行宽", "field")
        form.addWidget(self.dynamic)
        form.addWidget(self.timeout)
        form.addWidget(self.line_limit)
        self.help = label("", "hint", wrap=True)
        form.addWidget(self.help)
        form.addStretch(1)

        safeguards, options_body = panel(18, 12)
        top.addWidget(safeguards, 5)
        options_body.addLayout(row(image_icon("shield", VIOLET), label("文本保护", "section"), None))
        self.rpg = QWidget()
        body = box(self.rpg, gap=12)
        self.rpg_label = label("", "note", wrap=True)
        body.addWidget(self.rpg_label)
        for text in (
            "保留控制符、变量、标签、嵌套调用和换行",
            "按工程词表保护专名与语言标签",
            "校验比例、数值上下限、正负号和百分比",
        ):
            body.addLayout(row(image_icon("check", "#158973"), label(text, wrap=True)))
        body.addWidget(
            label("这些检查在翻译时自动生效。手工编辑触发的错误可在校对页中筛选。", "hint", wrap=True)
        )
        options_body.addWidget(self.rpg)
        self.unity = QWidget()
        body = box(self.unity, gap=13)
        self.dict_mode = choice(
            {"MatchOriginalText": "仅匹配原文的词条", "Full": "完整术语表", "None": "关闭"}
        )
        body.addLayout(field("术语发送方式", self.dict_mode))
        self.flags = {}
        for name, text in (
            ("ProtectGameText", "保护控制符、专名和数字语义"),
            ("FixDegeneration", "校验失败或截断时重试一次"),
            ("EnableShortDelay", "将请求延迟缩短至 0.1 秒"),
            ("DisableSpamChecks", "关闭 XUnity 频率检查"),
            ("Debug", "记录耗时与重试次数"),
        ):
            self.flags[name] = checkbox(text)
            body.addWidget(self.flags[name])
        options_body.addWidget(self.unity)
        options_body.addStretch(1)
        self.components, comp = panel(18, 13)
        main.addWidget(self.components)
        comp.addLayout(row(image_icon("plug", VIOLET), label("Unity 文字组件", "section"), None))
        self.component = choice(COMPONENTS)
        comp.addWidget(self.component)
        comp.addWidget(
            label(
                "先用常用组件。场景内的 3D 文字可选扩展组件。旧式 IMGUI 可能增加重复请求。", "hint", wrap=True
            )
        )
        comp.addWidget(divider())
        self.keep = memo("每行一个完整菜单项，例如“开始游戏”", height=106)
        self.buttons = memo("按钮名|图片名=译文", height=106)
        self.defaults_button = self.bind(button("补充常用按钮", kind="mini"), self.add_buttons)
        self.common = self.bind(button("补充菜单", kind="mini"), self.add_labels)
        entries = grid()
        entries.setColumnStretch(0, 1)
        entries.setColumnStretch(1, 1)
        entries.addLayout(row(label("已汉化菜单 · 原样保留", "field"), None, self.common), 0, 0)
        entries.addLayout(row(label("图片按钮 · 仅 Mono", "field"), None, self.defaults_button), 0, 1)
        entries.addWidget(self.keep, 1, 0)
        entries.addWidget(self.buttons, 1, 1)
        comp.addLayout(entries)
        comp.addWidget(
            label("图片按钮需要对象名和图片名同时命中。最多 64 条，不改动图片文件。", "hint", wrap=True)
        )
        main.addStretch(1)
        for widget in (self.mode, self.component, self.dict_mode):
            widget.currentIndexChanged.connect(self.changed)
        for widget in (self.history_count, self.chars, self.timeout, self.line_limit):
            widget.valueChanged.connect(self.changed)
        for widget in self.flags.values():
            widget.toggled.connect(self.changed)
        self.keep.textChanged.connect(self.changed)
        self.buttons.textChanged.connect(self.changed)
        self.loading = False

    def bind_workspace(self, ws):
        self.loading = True
        self.edited = False
        plugin = ws.unity
        for item in (self.components, self.timeout, self.unity):
            item.setVisible(plugin)
        self.line_limit.setVisible(not plugin)
        self.rpg.setVisible(not plugin)
        self.dynamic.setText("遗忘上文的空闲时间" if plugin else "校对参考行宽")
        self.history_count.setMaximum(10 if plugin else 1000)
        if plugin:
            data = ws.policy
            options(
                self.mode,
                {"Story": "长剧情 · 关联回顾", "Smart": "智能剧情", "Dialogue": "仅引号对白"},
                data["HistoryMode"],
            )
            self.history_count.setValue(data["HistorySize"])
            self.chars.setValue(data["HistoryChars"])
            self.timeout.setValue(data["HistoryTimeoutSeconds"])
            self.component.setCurrentIndex(self.component.findData(data["ComponentMode"]))
            self.dict_mode.setCurrentIndex(self.dict_mode.findData(data["DictMode"]))
            for key, widget in self.flags.items():
                widget.setChecked(data[key])
            self.keep.setPlainText("\n".join(data["KeepOriginal"]))
            self.buttons.setPlainText(button_lines(data["ImageButtonLabels"]))
            mono = ws.game is not None and ws.game.runtime == "Mono"
            self.buttons.setEnabled(mono or bool(data["ImageButtonLabels"]))
            self.defaults_button.setEnabled(mono)
        else:
            doc = ws.document
            settings = doc.options
            options(
                self.mode,
                {"story": "长剧情 · 关联回顾", "smart": "智能剧情", "all": "全部已译内容"},
                settings["context_mode"],
            )
            self.history_count.setValue(settings["context_size"])
            self.chars.setValue(settings["context_chars"])
            self.line_limit.setValue(settings["line_limit"])
            self.rpg_label.setText(
                f"当前文本含 {len(doc.boundaries):,} 处分段，{len(doc.speakers):,} 条对白带说话人。"
            )
        self.help.setText("填 0 句关闭历史。长剧情根据说话人和专名找回相关内容，优先保留最近的对白。")
        self.loading = False
        self.state()

    def changed(self, *_):
        if not self.loading:
            self.edited = True
            self.state()

    def state(self):
        self.reset.setEnabled(self.edited)
        ws = self.app.ws
        self.caption.setText(
            "有未保存的策略更改"
            if self.edited
            else "保存在当前工程 · 写入游戏需在接入页确认"
            if ws.game
            else "更改仅在当前文件会话中生效"
            if not ws.card
            else "独立保存到当前工程"
        )

    def story(self):
        self.mode.setCurrentIndex(0)
        self.history_count.setValue(6 if self.app.ws.unity else 8)
        self.chars.setValue(2048)
        self.timeout.setValue(120)

    def add_labels(self):
        entries = self.keep.toPlainText().splitlines() + [
            "开始游戏",
            "继续游戏",
            "玩法说明",
            "设置",
            "退出游戏",
            "游戏设置",
            "读取存档",
            "保存游戏",
            "删除存档",
            "返回标题",
            "返回主菜单",
            "操作说明",
            "画面设置",
            "声音设置",
            "语言设置",
        ]
        self.keep.setPlainText("\n".join(dict.fromkeys(v.strip() for v in entries if v.strip())))

    def add_buttons(self):
        self.buttons.setPlainText(button_lines({**BUTTONS, **button_map(self.buttons.toPlainText())}))

    def values(self):
        ws = self.app.ws
        if ws.unity:
            labels = list(
                dict.fromkeys(line.strip() for line in self.keep.toPlainText().splitlines() if line.strip())
            )
            return {
                **ws.policy,
                "HistoryMode": self.mode.currentData(),
                "HistorySize": self.history_count.value(),
                "HistoryChars": self.chars.value(),
                "HistoryTimeoutSeconds": self.timeout.value(),
                "DictMode": self.dict_mode.currentData(),
                "ComponentMode": self.component.currentData(),
                "ImageButtonLabels": button_map(self.buttons.toPlainText()),
                "KeepOriginal": labels,
                **{k: item.isChecked() for k, item in self.flags.items()},
            }
        return dict(
            terms=ws.terms,
            story_notes=ws.notes,
            context_size=self.history_count.value(),
            context_chars=self.chars.value(),
            context_mode=self.mode.currentData(),
            line_limit=self.line_limit.value(),
        )

    def apply(self, after=None):
        def finish(_):
            self.edited = False
            self.state()
            self.app.options_changed("策略已更新" + (" · 写入游戏前请重新预览" if self.app.ws.unity else ""))
            if after:
                after()

        self.app.change_options(self.values(), finish)
