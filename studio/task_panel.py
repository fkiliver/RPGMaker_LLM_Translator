"""Native task composer. Deciding what to run and submitting text are separate actions."""

from PySide6.QtWidgets import QSizePolicy, QWidget

from .harness.runner import SKILLS
from .icons import VIOLET
from .widgets import (
    Elide,
    box,
    button,
    checkbox,
    divider,
    image_icon,
    label,
    memo,
    panel,
    row,
    spin,
)

GOALS = {
    "terms": "整理角色名、地名和道具，给出统一译名。优先参考已确认的译文，标出歧义。",
    "story": "梳理人物关系、口吻和剧情线索，只保留能在对白里查证的事实。",
    "review": "检查已译对白的姓名、语义与数字条件，保留所有控制符和说话人格式。",
    "all": "先提取术语，再梳理关系，最后检查已译对白。",
}
_DETAIL = {
    "terms": ("book", "人物、地名、道具和译名冲突"),
    "story": ("history", "人物关系、称谓和口吻"),
    "review": ("shield", "语义、数字条件和控制符"),
}


class TaskPanel(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        body = box(self, 12, horizontal=True)
        task, left = panel(16, 9)
        flow, right = panel(16, 9)
        body.addWidget(task, 11)
        body.addWidget(flow, 9)
        self.templates = owner.bind(button("任务模板", "file", "mini"), owner.templates)
        left.addLayout(
            row(image_icon("spark", VIOLET, 19), label("任务目标", "section"), None, self.templates)
        )
        self.goal = memo("描述想解决的问题，例如只提取人物、地名和称谓。", kind="target")
        self.goal.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.goal.setMinimumHeight(65)
        self.goal.setPlainText(GOALS["terms"])
        left.addWidget(self.goal, 3)
        presets = row(gap=6)
        self.presets = {}
        for name, title in (("terms", "术语"), ("story", "剧情"), ("review", "校对"), ("all", "综合检查")):
            self.presets[name] = owner.bind(button(title, kind="mini"), lambda k=name: self.preset(k))
            presets.addWidget(self.presets[name])
        presets.addStretch()
        left.addLayout(presets)
        self.excerpt, sample = panel((12, 8, 12, 8), 4, "subtle")
        self.excerpt.setFixedHeight(102)
        self.origin = Elide("选区摘录", "field")
        sample.addLayout(row(image_icon("file", VIOLET, 15), self.origin))
        self.lines = []
        for _ in range(3):
            text = Elide("", "hint")
            self.lines.append(text)
            sample.addWidget(text)
        left.addWidget(self.excerpt)
        self.excerpt.hide()
        left.addWidget(divider())
        self.route = Elide("", "field")
        self.route.setFixedHeight(23)
        left.addLayout(row(image_icon("model", VIOLET), self.route))
        self.privacy = label("", "hint", wrap=True)
        left.addWidget(self.privacy)
        self.plan_info = label("可以直接勾选右侧步骤，也可根据任务生成计划。", "note", wrap=True)
        left.addWidget(self.plan_info)
        self.plan = owner.bind(button("生成计划", "spark", "soft"), owner.plan)
        self.plan_desc = Elide("只规划，不执行", "hint")
        left.addLayout(row(self.plan_desc, self.plan))
        self.amount = label("", "count")
        self.preview = owner.bind(button("预览输入", "file", "mini"), owner.preview)
        right.addLayout(row(label("执行计划", "section"), self.amount, None, self.preview))
        self.skills = {}
        self.detail = {}
        for key, (glyph, hint) in _DETAIL.items():
            mark = checkbox(SKILLS[key], key == "terms")
            mark.setToolTip(hint)
            self.skills[key] = mark
            mark.toggled.connect(owner.estimate)
            desc = Elide(hint, "hint")
            self.detail[key] = desc
            group = box(gap=3)
            group.addStretch()
            group.addWidget(mark)
            desc.setFixedHeight(18)
            group.addWidget(desc)
            group.addStretch()
            block, content = panel((12, 7, 12, 7), 10, "subtle", True)
            content.addWidget(image_icon(glyph, VIOLET, 17))
            content.addLayout(group, 1)
            right.addWidget(block, 1)
            mark.toggled.connect(lambda active, card=block: self._staged(card, active))
            self._staged(block, mark.isChecked())
        self.audit_box = QWidget()
        audit = box(self.audit_box, 6, horizontal=True)
        self.checks = spin(0, 12, 0, " 项")
        self.checks.setSpecialValueText("关闭")
        self.checks.setToolTip(
            "提取后，优先对照多种译名、已有记录和拟锁定项。每项占一步，"
            "只发送原选区内最多 12 条依据。只提供第二意见，绝不替换原建议。"
        )
        self.checks.valueChanged.connect(owner.estimate)
        audit.addWidget(label("交叉复查", "field"))
        audit.addWidget(Elide("冲突和锁定项优先", "hint"), 1)
        audit.addWidget(self.checks)
        right.addWidget(self.audit_box)
        self.audit_box.hide()
        self.batch = spin(1, 64, 12, " 行")
        self.budget = spin(1, 512, 8, " 步")
        self.batch.setToolTip("每批最多处理的文本行数。遇到长对白会进一步拆批。")
        self.budget.setToolTip("处理一批或复查一项为一步。达到上限会暂停，可从历史继续。")
        self.batch.valueChanged.connect(owner.estimate)
        self.budget.valueChanged.connect(owner.estimate)
        right.addLayout(row(label("每批", "field"), self.batch, 5, label("每轮", "field"), self.budget))
        self.estimate = label("", "hint", wrap=True)
        right.addWidget(self.estimate)
        self.start = owner.bind(button("开始分析", "play", "primary"), owner.start)
        self.start.setMinimumHeight(38)
        right.addWidget(self.start)
        self.goal.textChanged.connect(self.reset_plan)

    def summarize(self, plan):
        self.excerpt.setVisible(plan is not None and self.height() >= 490)
        self.has_sample = plan is not None
        if plan is None:
            return
        self.origin.setText(f"选区摘录   ·   共 {plan.selected:,} 行")
        indices = list(dict.fromkeys([0, len(plan.steps) // 2, len(plan.steps) - 1]))
        rows = [plan.steps[k].lines for k in indices]
        shown = {}
        for group in rows:
            for entry in group:
                if entry.id not in shown:
                    shown[entry.id] = entry
                    break
        if len(shown) < 3:
            for entry in rows[0]:
                if len(shown) < 3:
                    shown[entry.id] = entry
        selected = sorted(shown.values(), key=lambda item: item.id)
        for i, row_label in enumerate(self.lines):
            text = ""
            if i < len(selected):
                line = selected[i]
                text = f"第 {line.id} 行    " + " ".join(line.source.split())[:160]
            row_label.setText(text)
            row_label.setToolTip("\u2060" + text.replace("<", "‹"))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.excerpt.setVisible(getattr(self, "has_sample", False) and self.height() >= 490)
        self._fit_cards()

    def _fit_cards(self):
        limit = 398 if self.audit_box.isHidden() else 444
        for detail in self.detail.values():
            detail.setVisible(self.height() >= limit)

    @staticmethod
    def _staged(card, active):
        from .widgets import restyle

        restyle(card, "tint" if active else "subtle")

    def selected(self):
        return tuple(key for key, w in self.skills.items() if w.isEnabledTo(self) and w.isChecked())

    def preset(self, key):
        self.goal.setPlainText(GOALS[key])
        self.set_skills(tuple(SKILLS) if key == "all" else (key,))
        self.reset_plan()

    def set_skills(self, keys):
        for key, mark in self.skills.items():
            mark.setChecked(key in keys)

    def reset_plan(self):
        self.owner.focus = "all"
        self.plan_info.setText("可以按目标生成计划，也可以手动选择步骤。写入前会先展示原文依据。")
        self.owner.estimate()

    def mode_changed(self, mode, description):
        dedicated = mode == "sakura"
        self.audit_box.setVisible(mode == "model")
        self._fit_cards()
        self.route.setText(description)
        for key, mark in self.skills.items():
            mark.setEnabled(not dedicated or key == "terms")
            self.detail[key].setEnabled(not dedicated or key == "terms")
        if dedicated:
            self.set_skills(("terms",))
        for key, w in self.presets.items():
            w.setEnabled(not dedicated or key == "terms")
        self.plan.setEnabled(not dedicated)
        self.templates.setEnabled(not dedicated)
        self.goal.setReadOnly(dedicated)
        self.plan_desc.setText(
            {
                "model": "规划只发送目标和统计数据",
                "sakura": "专用模式使用固定翻译提示",
                "local": "根据任务关键词规划",
            }[mode]
        )
        self.plan.setText("模型规划" if mode == "model" else "本地规划")
        self.privacy.setText(
            {
                "model": "仅在开始后发送选区内的对白、译文、说话人和命中的术语与记忆。分析结果保存在本机。",
                "sakura": "本地识别名称，每批只发送最多 12 个待译词。使用「模型接口」的翻译配置，不发送对白和任务描述。",
                "local": "全程离线。使用说话人和已有译文等线索，不会推断新译名。自定义要求仅用于规划步骤。",
            }[mode]
        )
        if dedicated:
            self.plan_info.setText(
                "专用翻译模型只补充候选译名。需要分析剧情和语义时，请配置支持指令的分析模型。"
            )
