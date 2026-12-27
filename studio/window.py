"""One Windows desktop window. No embedded browser or shell launcher."""

import sys
import time
import traceback

from PySide6.QtCore import Qt, QThreadPool, QTimer, QSize, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QMainWindow, QMessageBox, QStackedWidget, QWidget


from . import VERSION
from .activity import ActivityPage, InspectPage
from .assistant_page import AssistantPage
from .bridge_page import BridgePage
from .editor_page import EditorPage
from .icons import icon
from .jobs import Job, message
from .library_page import LibraryPage
from .models_page import ModelsPage
from .operations import Operations
from .strategy_page import StrategyPage
from .terms_page import TermsPage
from .unity_page import UnityPage
from .widgets import (
    Artwork,
    Elide,
    action,
    box,
    button,
    divider,
    image_icon,
    label,
    menu_button,
    meter,
    named,
    panel,
    restyle,
    row,
)


class Studio(QMainWindow, Operations):
    plain_text = Qt.PlainText

    def __init__(self, *, bundle=None):
        super().__init__()
        self.setWindowTitle("游戏翻译助手")
        self.setMinimumSize(974, 603)
        self.resize(1330, 820)
        self.setAcceptDrops(True)
        self.ws = self.busy = self.running = None
        self.bundle = bundle
        self.last_folder = self.export_folder = ""
        self.active = "library"
        self.return_page = "editor"
        self.starting = True
        self.autosave = QTimer(self, singleShot=True, interval=650)
        self.autosave.timeout.connect(self.save_changes)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.failures = []
        self.last_save_error = ""
        self.central = named(QWidget(), "canvas")
        self.setCentralWidget(self.central)
        root = box(self.central, 0, horizontal=True)
        self.sidebar = self.build_sidebar()
        root.addWidget(self.sidebar)
        area = box(gap=0)
        root.addLayout(area, 1)
        area.addWidget(self.build_top())
        self.stack = named(QStackedWidget(), "pages")
        area.addWidget(self.stack, 1)
        area.addWidget(self.build_bottom())
        self.activity = ActivityPage(self)
        self.library = LibraryPage(self)
        self.editor = EditorPage(self)
        self.unity = UnityPage(self)
        self.terms = TermsPage(self)
        self.strategy = StrategyPage(self)
        self.models = ModelsPage(self)
        self.plus = BridgePage(self)
        self.inspect = InspectPage(self)
        self.assistant = AssistantPage(self)
        self.pages = dict(
            library=self.library,
            editor=self.editor,
            assistant=self.assistant,
            unity=self.unity,
            terms=self.terms,
            policy=self.strategy,
            model=self.models,
            tasks=self.activity,
            inspect=self.inspect,
            plus=self.plus,
        )
        for page in self.pages.values():
            self.stack.addWidget(page)
        self.starting = False
        self.refresh_nav()
        self.shortcuts = []
        for key, fn in (
            ("Ctrl+1", lambda: self.go("library")),
            ("Ctrl+2", lambda: self.go("editor")),
            ("Ctrl+3", lambda: self.go("terms")),
            ("Ctrl+4", lambda: self.go("policy")),
            ("Ctrl+5", lambda: self.go("model")),
            ("Ctrl+6", lambda: self.go("tasks")),
            ("Ctrl+7", lambda: self.go("assistant")),
            ("Ctrl+F", lambda: self.stack.currentWidget().focus_search()),
            ("Ctrl+O", self.choose_file),
            ("Ctrl+Shift+O", self.choose_library),
            ("Ctrl+S", self.save_command),
            ("Ctrl+Return", lambda: self.if_editor(self.editor.confirm_row)),
            ("Ctrl+Enter", lambda: self.if_editor(self.editor.confirm_row)),
            ("Ctrl+H", lambda: self.if_editor(self.replace_text)),
            ("Alt+Up", lambda: self.if_editor(lambda: self.editor.step(-1))),
            ("Alt+Down", lambda: self.if_editor(lambda: self.editor.step(1))),
            ("F8", lambda: self.if_editor(self.editor.find_issue)),
            ("Escape", lambda: self.inspect.cancel() if self.active == "inspect" and not self.busy else None),
        ):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(lambda f=fn: self.guard(f))
            self.shortcuts.append(shortcut)
        self.guard(self.library.reload)
        self.guard(self.models.load_local)
        self.model_changed()
        self.status.setText("就绪    ·    可以拖入游戏文件夹、EXE、JSON 或 TXT")
        self.go("library", fresh=False)

    def build_sidebar(self):
        frame, lay = panel(0, 0, "side")
        frame.setFixedWidth(194)
        mark = label()
        mark.setFixedSize(35, 35)
        mark.setPixmap(self.windowIcon().pixmap(QSize(35, 35), self.devicePixelRatioF()))
        brand = box(gap=0)
        brand.addWidget(label("游戏翻译助手", "brand"))
        brand.addWidget(label("SAKURA STUDIO", "subtitle"))
        lay.addLayout(row(mark, brand, gap=10, margins=(17, 21, 10, 22)))
        lay.addWidget(divider(True))
        self.nav = {}
        self.nav_icons = {}
        for title, entries in (
            (
                "工作空间",
                (
                    ("library", "工程库", "library", "Ctrl+1"),
                    ("editor", "翻译校对", "translate", "Ctrl+2"),
                    ("assistant", "智能助手", "spark", "Ctrl+7"),
                    ("terms", "术语表", "book", "Ctrl+3"),
                    ("policy", "翻译策略", "tune", "Ctrl+4"),
                    ("unity", "游戏接入", "plug", ""),
                ),
            ),
            (
                "工作台",
                (
                    ("model", "模型接口", "model", "Ctrl+5"),
                    ("tasks", "任务记录", "history", "Ctrl+6"),
                    ("plus", "Translator++", "link", ""),
                ),
            ),
        ):
            lay.addLayout(row(label(title, "navLabel"), margins=(24, 21, 18, 9)))
            nav = box(gap=4, margins=(12, 0, 12, 0))
            lay.addLayout(nav)
            for page, text, glyph, key in entries:
                btn = button("   " + text, kind="nav", tip=text + ("   " + key if key else ""))
                btn.setIconSize(QSize(19, 19))
                btn.setCheckable(True)
                btn.setAutoExclusive(False)
                btn.clicked.connect(lambda _=False, name=page: self.guard(lambda: self.go(name)))
                self.nav[page] = btn
                self.nav_icons[page] = glyph
                nav.addWidget(btn)
        lay.addStretch(1)
        self.art = Artwork()
        lay.addWidget(self.art, 6)
        return frame

    def build_top(self):
        frame, bar = panel((19, 0, 18, 0), 9, "top", True)
        frame.setFixedHeight(54)
        self.switch, self.project_menu = menu_button("选择工程", "folder", "switch")
        self.switch.setIconSize(QSize(23, 18))
        self.engine_tag = label("", "tag")
        self.engine_tag.setFixedHeight(25)
        bar.addWidget(self.switch)
        bar.addWidget(self.engine_tag)
        self.resume_button = button("返回校对", "arrow", "link")
        self.resume_button.clicked.connect(lambda: self.guard(self.resume))
        bar.addWidget(self.resume_button)
        bar.addStretch()
        self.bridge_badge = button("Translator++ 运行中", "link", "link")
        self.bridge_badge.setToolTip("Translator++ 本机接口正在运行")
        self.bridge_badge.clicked.connect(lambda: self.guard(lambda: self.go("plus")))
        self.bridge_badge.hide()
        bar.addWidget(self.bridge_badge)
        self.connection_button = button("设置模型", "model", "flat")
        self.connection_button.clicked.connect(lambda: self.guard(lambda: self.go("model")))
        bar.addWidget(self.connection_button)
        helper, tools = menu_button("", "help", "flat", "使用帮助和示例")
        action(tools, "打开内置示例", lambda: self.guard(self.demo), "book")
        action(tools, "体验智能助手", lambda: self.guard(self.demo_assistant), "spark")
        action(tools, "快捷键与使用帮助", self.help_box, "help")
        bar.addWidget(helper)
        return frame

    def help_box(self):
        QMessageBox.information(
            self,
            "游戏翻译助手  " + VERSION,
            "扫描游戏库或拖入目录，双击打开工程。模型设置统一在「模型接口」中修改。\n\n"
            "RPG Maker    提取文本，翻译、校对后另存补丁。\n"
            "Unity    检查运行环境，确认安装后运行游戏，回来刷新缓存。\n\n"
            "Ctrl+O      打开 JSON 或 TXT\nCtrl+Shift+O      扫描游戏库\n"
            "Ctrl+1 到 6      切换页面\nCtrl+7      智能助手 · 术语、剧情、校对和工程问答\nCtrl+F      查找\nCtrl+H      查找与替换\n"
            "Ctrl+S      保存当前编辑\nCtrl+Enter      确认并下一条\n"
            "F8      下一处问题\nAlt+↑ / ↓      上一条或下一条\nEsc      离开预览\n\n"
            "工程进度保存在本机，单独打开的文件请另存。",
        )

    def build_bottom(self):
        frame, bar = panel((20, 0, 18, 0), 10, "bottom", True)
        frame.setFixedHeight(40)
        bar.addWidget(image_icon("check", "#178a78", 15))
        self.status = Elide("", "hint")
        bar.addWidget(self.status, 1)
        self.task_label = label("", "accent")
        self.task_meter = meter()
        self.task_meter.setFixedWidth(114)
        self.stop = button("停止", "stop", "mini", "等待在途请求结束，然后保留已完成的译文")
        self.stop.clicked.connect(self.cancel)
        for widget in (self.task_label, self.task_meter, self.stop):
            widget.hide()
            bar.addWidget(widget)
        self.recover = button("重新载入", "refresh", "mini", "载入工程库中的最新版本。请先另存当前进度。")
        self.recover.clicked.connect(lambda: self.guard(self.reopen_saved))
        self.recover.hide()
        bar.addWidget(self.recover)
        self.save_status = label("本机工程库", "hint")
        bar.addWidget(self.save_status)
        return frame

    def if_editor(self, callback):
        if self.active == "editor" and self.ws and self.ws.document and not self.busy:
            callback()

    def sync_cards(self, cards):
        if self.starting:
            return
        from .tables import engine

        menu = self.project_menu
        menu.clear()
        action(menu, "全部工程", lambda: self.guard(lambda: self.go("library")), "library")
        menu.addSeparator()
        for card in [c for c in cards if not c["archived"]][:24]:
            name = card["name"].replace("&", "&&")
            name = name[:35] + "…" if len(name) > 36 else name
            text = f"{name}     ·     {engine(card)}"
            item = action(menu, text, lambda c=card: self.guard(lambda: self.open_card(c)), card["family"])
            item.setToolTip(card["folder"])
        menu.addSeparator()
        action(menu, "添加游戏…", lambda: self.guard(self.choose_folder), "add")
        action(menu, "打开文件…", lambda: self.guard(self.choose_file), "file")
        ws = self.ws
        name = ws.name if ws else "选择工程"
        self.switch.setToolTip(name)
        self.engine_tag.setVisible(bool(ws))
        if ws:
            self.engine_tag.setText(engine(ws.card) if ws.card else ws.engine + " · 临时")
        self.fit_top()
        self.update_saved()

    def refresh_nav(self):
        for key, btn in self.nav.items():
            enabled = bool(self.ws) or key in ("model", "tasks", "library", "plus", "assistant")
            if key == "unity":
                enabled = bool(self.ws and self.ws.game)
                btn.setVisible(enabled)
            if key == "policy" and self.ws and self.ws.unity and not self.ws.game:
                enabled = False
            if key == "terms" and self.busy and self.busy != "批量翻译":
                enabled = False
            if self.busy and self.running and self.running[0].assistant and key != self.active:
                enabled = False
            if key in ("policy", "assistant") and self.busy:
                enabled = False
            preview = "terms" if self.inspect.merge else "editor"
            active = self.active == key or key == preview and self.active == "inspect"
            btn.setEnabled(enabled)
            btn.setChecked(active)
            color = "#ffffff" if active else "#c1c6e2" if enabled else "#737d99"
            btn.setIcon(icon(self.nav_icons[key], color))
        self.resume_button.setVisible(bool(self.ws and self.active not in ("editor", "unity", "inspect")))
        if self.ws:
            self.resume_button.setText("返回接入" if self.return_page == "unity" else "返回校对")
        self.fit_top()

    def resume(self):
        self.go(self.return_page if self.ws else "library")

    def go(self, key, *, fresh=True):
        self.refresh_nav()
        if key in self.nav and not self.nav[key].isEnabled():
            return
        if self.active == "policy" and key != "policy" and self.strategy.edited:
            if not self.busy:
                self.strategy.apply(lambda: self.go(key))
            return
        if self.active == "library" and key != "library":
            self.library.flush()
        if key == "library" and fresh:
            if self.ws and not self.busy:
                self.save_changes()
            self.library.reload(self.ws.card["id"] if self.ws and self.ws.card else None)
        if key == "assistant":
            if self.active == "terms" and self.terms.edited and not self.terms.can_leave():
                self.refresh_nav()
                return
            self.assistant.sync()
        if key == "unity":
            self.unity.sync()
        if key == "plus":
            self.plus.sync()
        if key == "editor" and self.ws and self.ws.document:
            self.editor.summary()
        self.active = key
        if key in ("editor", "unity"):
            self.return_page = key
        self.stack.setCurrentWidget(self.pages[key])
        self.refresh_nav()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_top()

    def fit_top(self):
        if getattr(self, "starting", True):
            return
        self.bridge_badge.setText("接口运行中" if self.width() < 1190 else "Translator++ 运行中")
        extras = (self.engine_tag, self.resume_button, self.bridge_badge)
        # Reserve margins, help, dropdown, icons, button padding and spacing first.
        budget = self.width() - self.sidebar.width() - 210
        budget -= sum(item.sizeHint().width() + 9 for item in extras if not item.isHidden())
        project = self.ws.name if self.ws else "选择工程"
        model = self.connection().model or "配置模型接口"
        first, second = self.switch.fontMetrics(), self.connection_button.fontMetrics()
        left = min(280, max(60, budget - min(second.horizontalAdvance(model), budget // 2)))
        right = min(300, max(64, budget - min(first.horizontalAdvance(project), left)))
        self.switch.setText(first.elidedText(project, Qt.ElideRight, left).replace("&", "&&") + "   ▾")
        self.connection_button.setText(second.elidedText(model, Qt.ElideRight, right).replace("&", "&&"))

    def connection(self):
        return self.models.current()

    def model_changed(self):
        if self.starting:
            return
        name = self.connection().model
        self.fit_top()
        self.connection_button.setToolTip(name or "设置模型服务地址和参数")
        if self.ws and self.ws.game and not self.busy:
            self.ws.plan = None
            self.unity.sync()

    def guard(self, fn):
        try:
            fn()
            return True
        except Exception as err:
            if not isinstance(err, (OSError, ValueError)):
                self.failures.append(type(err).__name__)
                if not getattr(sys, "frozen", False):
                    traceback.print_exc()
            self.report(message(err))
            return False

    def report(self, text):
        self.toast(text, warning=True)
        self.activity.add("操作提示", "失败", text)

    def toast(self, text, *, warning=False):
        self.status.setText(text)
        restyle(self.status, "danger" if warning else "hint")

    def update_saved(self):
        self.recover.setVisible(bool(self.last_save_error and self.ws and self.ws.card and not self.busy))
        if self.last_save_error:
            self.save_status.setText("未保存 · 请导出副本")
            restyle(self.save_status, "danger")
            return
        doc = self.ws.document if self.ws else None
        if doc and not doc.key:
            text = "临时文件 · 请另存" if doc.unsaved else "独立文件"
        elif doc and doc.unsaved:
            text = "正在保存…"
        else:
            text = "工程已保存" if self.ws else "本机工程库"
        restyle(self.save_status, "hint")
        self.save_status.setText(text)

    def dirty(self):
        if not self.autosave.isActive() and self.ws and self.ws.document and self.ws.document.key:
            self.autosave.start()
        self.update_saved()

    def save_changes(self):
        try:
            self.save_project()
        except (ValueError, OSError) as err:
            if self.running and self.running[3]:
                self.cancel()
            self.report(message(err))

    def save_project(self, *, exported=False):
        try:
            if self.ws:
                self.ws.save(exported=exported)
                if self.active == "library":
                    self.library.update_progress(self.ws.card)
            self.last_save_error = ""
        except (ValueError, OSError) as err:
            self.last_save_error = message(err)
            raise
        finally:
            self.update_saved()

    def flush(self):
        self.autosave.stop()
        self.library.flush()
        self.save_project()
        if self.ws and self.ws.document:
            self.ws.document.remember(self.editor.current)

    def save_command(self):
        if self.busy:
            return
        if self.active == "terms" and self.terms.edited:
            self.terms.save_term()
        elif self.active == "model":
            self.models.save_local()
        elif self.active == "policy":
            self.strategy.apply()
        elif self.ws and self.ws.document and not self.ws.document.key and self.active == "editor":
            self.export_doc("progress")
        else:
            self.flush()
            self.toast("已保存到本机")

    def set_busy(self, active, cancellable=False):
        self.update_saved()
        self.task_meter.setVisible(active)
        self.task_label.setVisible(active)
        self.stop.setVisible(active and cancellable)
        self.stop.setEnabled(True)
        self.stop.setText("停止")
        self.switch.setDisabled(active)
        self.models.setDisabled(active)
        self.plus.setDisabled(active)
        self.strategy.setDisabled(active)
        self.inspect.setDisabled(active)
        self.unity.setDisabled(active)
        self.editor.set_busy(active)
        self.assistant.setDisabled(active)
        self.terms.setDisabled(active and not cancellable)
        self.terms.save.setDisabled(active)
        self.terms.delete.setEnabled(bool(self.terms.selected) and not active)
        self.terms.find.setEnabled(bool(self.ws and self.ws.document) and not active)
        self.refresh_nav()

    def run(self, label, fn, done, *, can_stop=False, on_error=None, assistant=False):
        if self.busy:
            raise ValueError("请等待当前任务完成。")
        self.busy = label
        job = Job(fn)
        job.assistant = assistant
        job.events.notice.connect(self.assistant.progress, Qt.QueuedConnection)
        self.running = job, done, on_error, can_stop, time.monotonic()
        job.events.ended.connect(self.end_job, Qt.QueuedConnection)
        job.events.results.connect(self.on_results, Qt.QueuedConnection)
        job.events.progress.connect(self.progress, Qt.QueuedConnection)
        self.task_label.setText(label)
        self.task_meter.setRange(0, 0)
        self.set_busy(True, can_stop)
        self.toast(label + "…")
        self.pool.start(job)

    def cancel(self):
        if self.running and self.running[3]:
            self.running[0].stop.set()
            self.stop.setEnabled(False)
            self.stop.setText("停止中")
            self.toast("正在停止助手，已完成的步骤会保留" if self.running[0].assistant
                       else "等待已发送的请求结束，已完成的译文会保留")

    @Slot(int, int, int)
    def progress(self, done, total, failures):
        self.task_meter.setRange(0, max(1, total))
        self.task_meter.setValue(done)
        self.task_label.setText(f"翻译 {done:,} / {total:,}" + (f"   失败 {failures}" if failures else ""))

    @Slot(object)
    def on_results(self, batch):
        doc = self.ws.document
        current_changed = False
        for src, value, error in batch:
            doc.set(src, doc.data[src] if error else value, checked=not error and src == value, error=error)
            current_changed |= src == self.editor.current
        if current_changed:
            self.editor.select_current()
        self.editor.changed()

    @Slot(object, object)
    def end_job(self, result, error):
        job, done, on_error, was_batch, start = self.running
        was_batch = was_batch and not job.assistant
        elapsed = time.monotonic() - start
        name = self.busy
        self.busy = self.running = None
        self.set_busy(False)
        if error:
            if on_error:
                self.guard(lambda: on_error(error))
            if was_batch:
                self.save_changes()
            self.activity.add(name, "失败", error)
            self.toast(error, warning=True)
            return
        detail = f"完成，用时 {elapsed:.1f} 秒"
        state = "成功"
        if job.assistant and isinstance(result, dict) and "status" in result:
            state = {"failed": "失败", "paused": "已暂停"}.get(result["status"], "成功")
            detail = result.get("error") or (
                f'{result["done"]}/{result["total"]} 步，{len(result["proposals"])} 条建议，用时 {elapsed:.1f} 秒'
            )
        if was_batch:
            failed, stopped = result
            state = "已停止" if stopped else "提醒" if failed else "成功"
            detail = f"已译 {self.ws.document.counts['done']:,} 条，失败 {failed:,} 条，用时 {elapsed:.1f} 秒"
        self.toast(name + " · " + detail)
        if self.guard(lambda: done(result)):
            self.activity.add(name, state, detail)
        self.update_saved()

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if not self.busy and len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()
            self.guard(lambda: self.open_path(urls[0].toLocalFile()))

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
            if self.running[3] and self.confirm(
                "任务仍在运行", "停止发送新请求并保存现有结果？任务停止后可关闭窗口。", "停止任务"
            ):
                self.cancel()
            else:
                self.toast("当前任务尚未结束，请稍后关闭")
            return
        if self.plus.bridge.running:
            event.ignore()
            self.plus.stop(close=True)
            return
        if not self.guard(self.flush):
            if not self.confirm(
                "工程尚未保存", "本机保存失败。可返回并另存副本。仍要关闭吗？", "放弃更改并关闭"
            ):
                event.ignore()
                return
        try:
            if not self.ask_save():
                event.ignore()
                return
        except Exception as err:
            self.report(message(err))
            event.ignore()
            return
        self.assistant.timer.stop()
        self.autosave.stop()
        self.library.timer.stop()
        self.pool.waitForDone()
        event.accept()
