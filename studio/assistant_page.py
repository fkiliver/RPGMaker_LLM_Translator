"""One native entry point for planning, grounded tools, review and read-only Q&A."""

from collections import Counter

from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtWidgets import QDialog, QStackedWidget, QWidget

from .analyst import Analyst
from .assistant_tools import AssistantTools
from .harness import approval, planner, runner
from .harness.project import Snapshot
from .harness.provider import Provider
from .harness.store import Store
from .history_dialog import HistoryDialog
from .research_panel import ResearchPanel
from .suggestion_panel import SuggestionPanel
from .task_panel import TaskPanel
from .widgets import (
    Elide,
    Page,
    Segment,
    box,
    button,
    choice,
    label,
    panel,
    row,
    scroll,
    spin,
)

_TABS = {"task": "分析任务", "results": "审核建议", "ask": "工程问答"}


class AssistantPage(Page, AssistantTools):
    def __init__(self, app):
        super().__init__(app, "智能助手", "从工程文本中提取术语、梳理剧情和检查译文")
        self.body.setSpacing(12)
        self.analyst = Analyst(app)
        self.store = Store()
        self.snapshot = self.record = self.undo = self.chat_scope = None
        self.focus = "all"
        self.undo_run = None
        self.sample_ids = ()
        self.profile = self.add_button("分析模型", self.settings, "model")
        self.memories = self.add_button("剧情记忆", self.notes, "book")
        self.history = self.add_button("任务历史", self.show_history, "history")
        self.new = self.add_button("新建任务", self.new_task, "add", "soft")
        self.tabs = Segment(_TABS)
        self.tabs.buttons["results"].setEnabled(False)
        self.tabs.changed.connect(self.switch)
        self.mode = choice(runner.MODES)
        self.scope = choice(runner.SCOPES)
        self.mode.setFixedWidth(148)
        self.scope.setFixedWidth(157)
        self.scope.setToolTip("工程问答和分析都只会读取这个范围。当前场景按游戏数据的分段标记识别。")
        self.options_bar = QWidget()
        options = box(self.options_bar, 7, horizontal=True)
        options.addWidget(self.tabs)
        self.context = Elide("", "hint")
        self.context.setAlignment(Qt.AlignRight)
        options.addWidget(self.context, 1)
        self.range_widget = QWidget()
        numbers = box(self.range_widget, 4, horizontal=True)
        self.start_line, self.end_line = spin(1, 1, 1), spin(1, 1, 1)
        for control in (self.start_line, self.end_line):
            control.setFixedWidth(88)
            control.valueChanged.connect(self.scope_changed)
        numbers.addWidget(self.start_line)
        numbers.addWidget(label("至", "hint"))
        numbers.addWidget(self.end_line)
        self.range_widget.hide()
        options.addWidget(self.range_widget)
        self.sampling = QWidget()
        sampling = box(self.sampling, 5, horizontal=True)
        self.limit = spin(1, 4096, 96, " 行")
        self.limit.setToolTip("从整个工程选取有代表性的日文片段，上限 4096 行。调整后请重新抽样。")
        self.limit.valueChanged.connect(self.drop_sample)
        self.sample = self.bind(button("抽样", "scan", "mini"), self.pick_sample)
        sampling.addWidget(self.limit)
        sampling.addWidget(self.sample)
        self.sampling.hide()
        options.addWidget(self.sampling)
        options.addWidget(self.scope)
        options.addWidget(self.mode)
        self.body.addWidget(self.options_bar)
        self.deck = QStackedWidget()
        self.body.addWidget(self.deck, 1)
        self.timer = QTimer(self, singleShot=True, interval=80)
        self.timer.timeout.connect(self._estimate)
        self.task = TaskPanel(self)
        self.results = SuggestionPanel(self)
        self.chat = ResearchPanel(self)
        self.deck.addWidget(self.task)
        self.deck.addWidget(scroll(self.results))
        self.deck.addWidget(self.chat)
        empty, layout = panel(24, 13)
        layout.addStretch()
        for text, style in (
            ("还没有可以分析的游戏文本", "headline"),
            ("Unity 请先接入游戏并让对白出现在屏幕上，然后刷新缓存。", "hint"),
            ("在此之前可以配置分析模型或手动整理剧情记忆。", "hint"),
        ):
            hint = label(text, style)
            hint.setAlignment(Qt.AlignCenter)
            layout.addWidget(hint)
        connect = self.bind(button("游戏接入", "plug", "primary"), lambda: app.go("unity"))
        refresh = self.bind(button("刷新缓存", "refresh"), app.reload_cache)
        manual = self.bind(button("选择缓存", "file"), lambda: app.reload_cache(True))
        layout.addLayout(row(None, connect, refresh, manual, None))
        layout.addStretch()
        self.deck.addWidget(empty)
        intro, guide = panel(28, 14)
        guide.addStretch(1)
        for text, style in (
            ("从一段游戏对白开始", "headline"),
            ("打开工程后，可以直接提问、整理术语和剧情记忆，也能逐条检查译文。", "field"),
            ("内置示例包含两个场景、译名冲突和控制符错误。选择本地规则可离线体验。", "hint"),
        ):
            hint = label(text, style)
            hint.setAlignment(Qt.AlignCenter)
            guide.addWidget(hint)
        self.demo = self.bind(button("体验助手示例", "spark", "primary"), app.demo_assistant)
        guide.addLayout(
            row(
                None,
                self.demo,
                self.bind(button("选择游戏", "folder"), app.choose_folder),
                self.bind(button("打开文本", "file"), app.choose_file),
                None,
            )
        )
        guide.addStretch(1)
        self.deck.addWidget(intro)
        self.mode.currentIndexChanged.connect(self.mode_changed)
        self.scope.currentIndexChanged.connect(self.scope_changed)
        self.chat.asked.connect(lambda question: app.guard(lambda: self.ask(question)))
        self.chat.jump.connect(lambda number: app.guard(lambda: self.jump(number)))

    def bind_workspace(self):
        self.record = self.undo = self.snapshot = self.chat_scope = None
        self.sample_ids = ()
        self.tabs.select("task")
        self.tabs.buttons["results"].setEnabled(False)
        self.tabs.buttons["results"].setText(_TABS["results"])
        self.chat.reset()
        self.results.reset()
        self.task.summarize(None)
        self.task.preset("terms")
        self.scope.setCurrentIndex(0)
        self.auto_mode()
        count = len(self.app.ws.document.keys) if self.app.ws.document else 1
        self.start_line.setRange(1, max(1, count))
        self.end_line.setRange(1, max(1, count))
        self.start_line.setValue(1)
        self.end_line.setValue(max(1, count))

    def auto_mode(self):
        conn = self.analyst.connection(self.app.connection())
        name = conn.model.casefold()
        mode = "local" if not name else "sakura" if "sakura" in name and self.analyst.follow else "model"
        self.mode.setCurrentIndex(self.mode.findData(mode))

    def sync(self):
        ws = self.app.ws
        if not ws:
            self.caption.setText("分析前可独立设置模型，所有建议由你审核。")
            self.deck.setCurrentIndex(4)
            self.options_bar.hide()
            for control in (self.memories, self.history, self.new):
                control.hide()
            return
        self.memories.show()
        self.history.show()
        self.memories.setText(f"剧情记忆  {len(ws.notes)}")
        self.options_bar.setVisible(bool(ws.document))
        self.history.setEnabled(bool(ws.document))
        self.new.setEnabled(bool(ws.document))
        if not ws.document:
            self.new.hide()
            self.caption.setText("Unity 工程 · 尚未读取翻译缓存")
            self.deck.setCurrentIndex(3)
            return
        before = self.snapshot
        self.snapshot = Snapshot.capture(ws)
        if before and before.fingerprint != self.snapshot.fingerprint:
            self.drop_sample()
            self.chat.reset()
            self.undo = None
            if self.record:
                self.display(self.record, select=False, retain=True)
        self.switch(self.tabs.value)

    def switch(self, key):
        if not self.snapshot or key == "results" and not self.record:
            return
        self.tabs.select(key)
        self.deck.setCurrentIndex(tuple(_TABS).index(key))
        self.new.setVisible(key != "task")
        self.scope.setVisible(key != "results")
        self.mode.setVisible(key != "results")
        self.mode_changed(reset=False)
        self.estimate()

    def mode_changed(self, *_args, reset=True):
        mode = self.mode.currentData()
        base = self.app.connection()
        if reset:
            self.task.reset_plan()
            self.chat.reset()
        if mode == "model":
            description = self.analyst.description(base)
        elif mode == "sakura":
            description = "翻译接口 · " + (base.model or "尚未选择模型")
        else:
            description = "本地规则 · 不连接模型"
        self.task.mode_changed(mode, description)
        if self.snapshot:
            self.caption.setText(self._caption(description))
            self.scope_changed(reset=False)

    def _caption(self, description):
        if self.tabs.value == "results" and self.record:
            config = self.record["config"]
            name = config.get("model", "本地规则")
            desc = config["instruction"] or "、".join(runner.SKILLS.get(s, "") for s in config["skills"])
            return f"{name}   ·   {desc}"
        if self.tabs.value == "ask":
            return (
                description if self.mode.currentData() == "model" else "只读检索 · 本地查找，不调用翻译模型"
            )
        return (
            f"{len(self.snapshot.lines):,} 行文本    ·    {len(self.snapshot.terms):,} 条术语"
            f"    ·    {len(self.snapshot.notes):,} 条记忆"
        )

    def scope_changed(self, *_args, reset=True):
        self.range_widget.setVisible(self.tabs.value != "results" and self.scope.currentData() == "range")
        self.sampling.setVisible(self.tabs.value != "results" and self.scope.currentData() == "sample")
        if reset:
            self.chat.reset()
            if (
                self.snapshot
                and self.sender() is self.scope
                and self.scope.currentData() == "sample"
                and not self.sample_ids
            ):
                self.app.guard(self.pick_sample)
        self.estimate()

    def drop_sample(self, *_):
        self.sample_ids = ()
        self.chat.reset()
        self.estimate()

    def pick_sample(self):
        from .harness.sampling import sample

        snapshot = self.snapshot
        limit = self.limit.value()
        self.drop_sample()

        def finish(ids):
            self.sample_ids = ids
            self.estimate()
            text = f"已选择 {len(ids):,} 行，执行前可在输入预览中核对出处。"
            if not ids:
                text = "没有可用的日文样本。请切换范围。"
            self.app.toast(text, warning=not ids)

        self.app.run("跨场景抽样", lambda _: sample(snapshot.lines, limit), finish, assistant=True)

    def estimate(self, *_):
        self.timer.start()

    def _range(self):
        editor = self.app.editor
        scope = self.scope.currentData()
        current = editor.current
        rows = []
        start = self.start_line.value()
        if scope in ("selected", "scene"):
            if current not in editor.doc.index:
                raise ValueError("请先在校对页选中一条原文。")
            start = editor.doc.index[current] + 1
            rows = [start]
        elif scope == "sample":
            if not self.sample_ids:
                raise ValueError("请点击「抽样」选择有代表性的日文片段。")
            rows = self.sample_ids
        elif scope == "visible":
            if editor.delayed.isActive():
                editor.refilter()
            rows = [editor.doc.index[src] + 1 for src in editor.model.items]
        return {"scope_mode": scope, "start": start, "end": self.end_line.value(), "ids": tuple(rows)}

    def _request(self):
        skills = self.task.selected()
        auto = self.mode.currentData() == "model" and bool({"terms", "story"}.intersection(skills))
        self.task.audit_box.setEnabled(auto)
        return runner.Request(
            skills=skills,
            cross_checks=self.task.checks.value() if auto else 0,
            mode=self.mode.currentData(),
            batch=self.task.batch.value(),
            max_batches=self.task.budget.value(),
            instruction=self.task.goal.toPlainText().strip(),
            focus=self.focus,
            structured=self.analyst.structured,
            reasoning=self.analyst.reasoning,
            **self._range(),
        )

    def _estimate(self):
        if not self.snapshot or self.app.busy:
            return
        tab = self.tabs.value
        if tab == "results":
            self.context.setText("仅写入勾选项  ·  不修改游戏文件")
            return
        try:
            if tab == "ask":
                rows = self.snapshot.select(**self._range())
                self.context.setText(f"范围内 {len(rows):,} 行")
                return
            request = self._request()
            plan = runner.schedule(self.snapshot, request, include_context=False)
        except ValueError as exc:
            self.task.summarize(None)
            self.task.estimate.setText(str(exc))
            self.task.amount.setText("0 步")
            self.context.setText("")
            self.task.start.setEnabled(False)
            return
        self.task.start.setEnabled(True)
        self.task.summarize(plan)
        total = len(plan.steps) + request.cross_checks
        self.task.amount.setText(("最多 " if request.cross_checks else "") + f"{total:,} 步")
        self.context.setText(f"选中 {plan.selected:,} 行")
        steps = min(request.max_batches, total)
        cost = "仅在本机执行" if request.mode == "local" else f"最多 {steps} 次生成，另计格式协商和重试"
        extra = "。到达上限会暂停，可续跑" if steps < total else ""
        skipped = f"。跳过 {plan.skipped} 条空白或过长文本" if plan.skipped else ""
        self.task.estimate.setText(f"本轮 {steps} 步，{cost}{extra}{skipped}。")

    def _connection(self, mode):
        if mode == "local":
            return None
        base = self.app.connection()
        conn = base if mode == "sakura" else self.analyst.connection(base)
        try:
            conn.validate()
        except ValueError as exc:
            advice = "请在「模型接口」配置翻译模型。" if mode == "sakura" else "请先配置「分析模型」。"
            raise ValueError(advice + str(exc)) from None
        return conn

    def open_task(self, preset="terms", scope="all", *, chat=False):
        self.app.go("assistant")
        if self.app.active != "assistant" or not self.snapshot:
            return
        self.new_task()
        self.scope.setCurrentIndex(self.scope.findData(scope))
        if chat:
            self.switch("ask")
            self.chat.question.setFocus()
        else:
            self.task.preset(preset)

    def new_task(self):
        self.switch("task")
        self.task.goal.setFocus()

    def plan(self):
        self.app.flush()
        facts = self.snapshot.facts
        goal = self.task.goal.toPlainText()
        mode = self.mode.currentData()
        conn = self._connection(mode)
        self.guard_input(goal)
        if not conn:
            self._planned(planner.plan(goal, facts))
            return
        structured, reasoning = self.analyst.structured, self.analyst.reasoning

        def run(job):
            ask = Provider(conn, cancelled=job.stop.is_set, structured=structured, reasoning=reasoning)
            return planner.plan(goal, facts, ask)

        self.app.run(
            "生成计划",
            run,
            self._planned,
            can_stop=True,
            assistant=True,
            on_error=self.task.plan_info.setText,
        )

    def _planned(self, plan):
        self.focus = plan.focus
        self.task.set_skills(plan.skills)
        self.task.plan_info.setText(" ".join((plan.summary, *plan.warnings)))
        self.estimate()

    def dirty(self):
        return bool(
            self.record and (self.results.items != self.results.originals or self.results.model.selected)
        )

    def can_leave(self):
        return not self.dirty() or self.app.confirm(
            "尚有审核中的建议",
            "勾选和手动调整尚未写入。要放弃这些调整吗？原始建议仍可从任务历史查看。",
            "放弃调整",
        )

    def start(self):
        if not self.can_leave():
            return
        self.app.flush()
        snapshot = self.snapshot
        request = self._request()
        conn = self._connection(request.mode)
        self.guard_input(request.instruction)
        request.config(conn)
        plan = runner.schedule(snapshot, request, include_context=False)
        title = "运行任务"
        if request.mode != "local":
            steps = min(request.max_batches, len(plan.steps) + request.cross_checks)
            checks = (
                f"\n提取后最多复查 {request.cross_checks} 项，逐项发送候选及原选区内最多 12 条匹配摘录。"
                if request.cross_checks
                else ""
            )
            fields = (
                "本地提取的候选词"
                if request.mode == "sakura"
                else "选区内的原文、译文、说话人、命中的术语与剧情记忆"
            )
            if not self.app.confirm(
                "确认发送分析数据",
                f"将向 {conn.model} 提交{fields}。\n\n接口  {conn.route}\n"
                f"范围  {plan.selected:,} 行，本轮最多 {steps} 步，另计接口协商与重试。{checks}"
                "\n\n任务描述与建议会保存在本机。通过审核后才写入工程。",
                "开始分析",
            ):
                return
            title = "模型分析" if request.mode == "model" else "专名补译"
        self._execute(title, snapshot, conn, request=request)

    def resume(self):
        if not self.record or not self.can_leave():
            return
        self.app.flush()
        request = runner.Request.restore(self.record["config"])
        conn = self._connection(request.mode)
        self.guard_input(request.instruction)
        checks = (
            f"含最多 {request.cross_checks} 项交叉复查，每项至多 12 条摘录。"
            if request.cross_checks
            else ""
        )
        if conn and not self.app.confirm(
            "继续分析",
            f"将继续向 {conn.model} 提交原选区的剩余内容。\n{conn.route}\n"
            f"最多再执行 {request.max_batches} 步，仍使用此任务的结构化输出和推理设置。{checks}",
            "继续执行",
        ):
            return
        self._execute("继续分析", self.snapshot, conn, resume=self.record["id"])

    def _execute(self, title, snapshot, conn, **kwargs):
        store = self.store

        def run(job):
            return runner.execute(
                snapshot,
                store,
                connection=conn,
                cancelled=job.stop.is_set,
                progress=job.events.notice.emit,
                **kwargs,
            )

        self.app.run(title, run, self.display, can_stop=True, assistant=True)

    def display(self, record, *, select=True, retain=False):
        self.record = record
        button = self.tabs.buttons["results"]
        button.setEnabled(True)
        button.setText(f"审核建议  {len(record['proposals'])}")
        self.results.show_record(
            self.snapshot, record, self.undo is not None and self.undo_run == record["id"], retain=retain
        )
        if select:
            self.switch("results")
        if record["status"] == "failed":
            self.app.toast(record["error"], warning=True)

    def show_history(self):
        if not self.can_leave():
            return
        snapshot = self.snapshot
        dialog = HistoryDialog(self.app, self.store, snapshot.scope, snapshot.fingerprint)
        try:
            accepted = dialog.exec() == QDialog.Accepted
            if accepted:
                record = self.store.load(snapshot.scope, dialog.run_id)
                if record:
                    self.display(record)
                    return
            if self.record and not self.store.load(snapshot.scope, self.record["id"]):
                self.record = None
                self.tabs.buttons["results"].setText(_TABS["results"])
                self.tabs.buttons["results"].setEnabled(False)
                self.switch("task")
        finally:
            dialog.deleteLater()

    def apply(self):
        selected = self.results.selected()
        if not selected:
            return
        if self.app.terms.edited and not self.app.terms.can_leave():
            return
        self.app.flush()
        counts = Counter(p.kind for p in selected.values())
        overwrites = sum(
            1 for p in selected.values() if p.kind != "edit" and approval.existing(p, self.snapshot)
        )
        details = "、".join(f"{n} 条{approval.KINDS[k]}" for k, n in counts.items())
        if overwrites:
            details += f"。将覆盖 {overwrites} 条已有术语或记忆"
        if any(p.lock for p in selected.values()):
            details += "。锁定译名将用于后续翻译"
        ws, record, store = self.app.ws, self.record, self.store
        warning = "未选中的建议会被舍弃。"
        if record["done"] != record["total"]:
            warning += "本任务尚未完成，写入后会结束剩余步骤。"
        if not ws.document.key:
            warning += "临时文件需另存进度副本。"
        if ws.game:
            warning += "游戏配置不会自动更改，请到「游戏接入」预览并应用。"
        if not self.app.confirm(
            "将建议写入工程",
            f"{details}。\n\n{warning}\n译文仍需人工校对。继续编辑前，可在本页撤销本次写入。",
            "确认写入",
        ):
            return

        def apply_job(_):
            return approval.apply(ws, record, store, selected, overwrite=bool(overwrites))

        self.app.run("写入建议", apply_job, self._changed, assistant=True)

    def follow_up(self):
        self.app.go("unity" if self.app.ws.game else "editor")

    def revert(self):
        if self.undo and self.app.confirm(
            "撤销助手写入", "将还原上一次助手写入的术语、剧情记忆和译文。", "撤销写入"
        ):
            self.app.flush()
            ws, undo = self.app.ws, self.undo
            self.app.run("撤销写入", lambda _: approval.revert(ws, undo), self._changed, assistant=True)

    def _changed(self, result):
        ws = self.app.ws = result.workspace
        self.undo = result.undo
        self.undo_run = self.record["id"] if self.undo else None
        previous = self.app.editor.current
        self.app.editor.doc = ws.document
        self.app.editor.undo_stack.clear()
        self.app.editor.pending_edit = None
        self.app.editor.refilter(previous)
        self.app.terms.bind_workspace(ws)
        self.app.strategy.bind_workspace(ws)
        if ws.game:
            self.app.unity.bind_workspace(ws)
        self.app.refresh_nav()
        self.drop_sample()
        self.snapshot = Snapshot.capture(ws)
        updated = None
        if self.undo and not result.warning:
            try:
                updated = self.store.load(self.snapshot.scope, self.record["id"])
            except (OSError, ValueError):
                self.app.toast("写入已生效，读取本机任务记录失败。", warning=True)
        if self.undo and updated and updated["status"] == "applied":
            self.display(updated)
        elif self.undo:
            self.results.readonly = True
            self.results.model.selected.clear()
            self.results.model.allowed.clear()
            self.results.undo.show()
            self.results.apply.hide()
            self.results.resume.hide()
        else:
            self.record = None
            self.tabs.buttons["results"].setEnabled(False)
            self.tabs.buttons["results"].setText(_TABS["results"])
            self.switch("task")
        self.memories.setText(f"剧情记忆  {len(ws.notes)}")
        if result.warning:
            self.app.toast(result.warning, warning=True)
        else:
            self.app.toast("已撤销上次写入" if not self.undo else "已写入所选建议，未修改游戏文件")

    @Slot(str)
    def progress(self, message):
        if self.app.busy:
            self.app.toast(message)

    def focus_search(self):
        control = {"task": self.task.goal, "results": self.results.search, "ask": self.chat.question}[
            self.tabs.value
        ]
        control.setFocus()
        control.selectAll()
