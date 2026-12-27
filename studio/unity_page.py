"""Unity installation, file review, rollback and diagnostics in the main window."""

from urllib.parse import urlsplit

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSizePolicy, QWidget

from desktop import policy, translation_cache as cache

from .icons import VIOLET
from .strategy_page import COMPONENTS
from .tables import Delegate, RowsModel
from .widgets import (
    STRETCH,
    Elide,
    Page,
    Table,
    action,
    box,
    button,
    divider,
    image_icon,
    label,
    menu_button,
    panel,
    restyle,
    row,
    scroll,
)


class UnityPage(Page):
    def __init__(self, app):
        super().__init__(app, "游戏接入", "识别游戏环境，预览改动后安装")
        self.tools, menu = menu_button("工具", "tune")
        self.toolbar.addWidget(self.tools)
        action(menu, "从 INI 导入策略…", lambda: app.guard(self.import_ini), "upload")
        action(menu, "导出插件配置 INI…", lambda: app.guard(self.export_ini), "save")
        action(menu, "检查游戏日志", lambda: app.guard(self.diagnose), "search")
        action(menu, "另选日志文件…", lambda: app.guard(lambda: self.diagnose(True)), "file")
        action(menu, "重新识别目录", lambda: app.guard(lambda: app.open_card(app.ws.card)), "refresh")
        self.restore = self.add_button("撤销接入", self.rollback, "undo")
        self.prepare = self.add_button("预览改动", self.preview, "scan", "primary")
        self.apply = self.add_button("确认安装", self.install, "plug", "primary")
        self.apply.hide()

        content = QWidget()
        self.area = scroll(content)
        self.body.addWidget(self.area, 1)
        main = box(content, gap=12)
        self.summary, summary = panel(14, 8)
        main.addWidget(self.summary)
        self.name = Elide("", "headline")
        self.state = label("", "tag")
        summary.addLayout(row(image_icon("unity", VIOLET, 24), self.name, self.state, gap=11))
        self.path = Elide("", "hint")
        self.path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        summary.addWidget(self.path)
        self.warning = label("", "warning", wrap=True)
        summary.addWidget(self.warning)

        configuration = row(gap=14)
        main.addLayout(configuration)
        settings, left = panel(14, 8)
        configuration.addWidget(settings, 1)
        left.addLayout(
            row(
                image_icon("model", VIOLET),
                label("翻译服务", "section"),
                None,
                self.bind(button("更改模型", kind="mini"), lambda: app.go("model")),
            )
        )
        self.model, self.route = Elide("", "field"), Elide("", "hint")
        left.addWidget(self.model)
        left.addWidget(self.route)
        left.addWidget(divider())
        self.sampling = Elide("", "hint")
        left.addWidget(self.sampling)

        strategy, right = panel(14, 8)
        configuration.addWidget(strategy, 1)
        right.addLayout(
            row(
                image_icon("shield", VIOLET),
                label("工程策略", "section"),
                None,
                self.bind(button("调整策略", kind="mini"), lambda: app.go("policy")),
            )
        )
        self.summary_text = Elide("", "field")
        self.mode, self.terms = Elide("", "hint"), Elide("", "hint")
        right.addWidget(self.summary_text)
        right.addWidget(self.mode)
        right.addWidget(divider())
        right.addWidget(self.terms)

        files, log = panel(14, 8)
        main.addWidget(files, 1)
        self.files_title, self.action_note = label("依赖与插件", "section"), Elide("", "hint")
        log.addLayout(row(image_icon("file", VIOLET), self.files_title, self.action_note))
        self.model_files = RowsModel(["操作", "文件", "大小"], lambda item: item)
        self.table = Table(self.model_files, 34)
        self.table.columns(103, STRETCH, 105)
        self.table.setMinimumHeight(125)
        self.table.setMaximumHeight(450)
        self.table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        Delegate(self.table, secondary=(2,))
        log.addWidget(self.table, 1)
        self.preview_note = label("", "hint", wrap=True)
        log.addWidget(self.preview_note)
        self.events = label("", "note", wrap=True)
        self.events.hide()
        main.addWidget(self.events)
        self.cache, cache_body = panel((14, 8, 14, 8), 8)
        self.body.addWidget(self.cache)
        self.cache_info = Elide("", "hint")
        self.read = self.bind(button("刷新缓存", "refresh", "flat"), lambda: app.reload_cache())
        self.review = self.bind(button("校对译文", "translate", "soft"), lambda: app.go("editor"))
        cache_body.addLayout(
            row(
                image_icon("book", VIOLET),
                label("翻译缓存", "section"),
                self.cache_info,
                self.read,
                self.review,
            )
        )

    def bind_workspace(self, ws):
        self.events.hide()
        self.area.verticalScrollBar().setValue(0)
        self.sync()

    def sync(self):
        ws = self.app.ws
        if not ws or not ws.game:
            return
        game = ws.game
        self.caption.setText(f"Unity    /    {game.runtime}    /    {game.arch}    /    {game.loader}")
        self.path.setText(str(ws.root))
        self.name.setText(ws.name)
        self.state.setText("已检测到插件" if ws.installed else "尚未接入")
        restyle(self.state, "good" if ws.installed else "tag")
        self.restore.setEnabled(bool(ws.undo))
        conn = self.app.connection()
        self.model.setText(conn.model or "请先选择模型")
        try:
            self.route.setText(conn.route)
        except ValueError:
            self.route.setText("请检查模型接口地址")
        self.sampling.setText(f"{conn.api}    ·    并发 {conn.workers}    ·    超时 {conn.timeout} 秒")
        policy = ws.policy
        protect = "已开启文本保护" if policy["ProtectGameText"] else "文本保护关闭"
        self.summary_text.setText(f"上文 {policy['HistorySize']} 句    ·    {protect}")
        self.mode.setText(COMPONENTS[policy["ComponentMode"]])
        self.terms.setText(
            f"术语 {len(ws.active_terms)} 条    ·    图片按钮 {len(policy['ImageButtonLabels'])} 条"
        )
        self.show_cache()
        warnings = []
        if ws.info["missing_bootstrap"]:
            warnings.append("未检测到 " + "、".join(ws.info["missing_bootstrap"]) + "，请确认加载器可用。")
        if ws.warning:
            warnings.append(ws.warning)
        if ws.legacy.get("endpoint") and ws.legacy.get("endpoint") != self.route.text():
            warnings.append("工程已有不同的接口。确认安装后将使用当前工作台的模型地址。")
        if ws.legacy.get("useapikey", "").lower() == "true" and not conn.use_key:
            warnings.append("原插件需要密钥，当前模型未启用 Unity 读取环境变量。")
        if conn.use_key:
            warnings.append("请确保启动游戏时可读取环境变量 SAKURA_API_KEY。")
        self.warning.setText("  ".join(warnings))
        self.warning.setVisible(bool(warnings))
        if not ws.plan:
            self.dependencies()

    def show_cache(self):
        ws = self.app.ws
        if ws.document:
            stat = ws.document.stats()
            self.cache_info.setText(f"已校 {stat['done']} / {stat['total']}   ·   待复核 {stat['alerts']}")
        else:
            self.cache_info.setText(ws.cache_note or "游戏产生对白后可在这里刷新")
        self.review.setEnabled(bool(ws.document))

    def dependencies(self):
        ws = self.app.ws
        packages = ws.info["packages"]
        rows = [
            ("已备好" if p["local"] else "需下载", p["title"], self.file_size(p["size"])) for p in packages
        ]
        plugin = ws.bundle[0].get(ws.game.runtime)
        rows.append(
            (
                "待检查" if ws.installed else "将添加",
                ws.game.plugin,
                self.file_size(plugin.stat().st_size) if plugin and plugin.is_file() else "缺失",
            )
        )
        rows.append(("待合并", ws.game.config, "INI"))
        self.files_title.setText("依赖与插件")
        self.action_note.setText("仅检测，尚未改动游戏")
        self.model_files.reset(rows)
        self.prepare.show()
        self.apply.hide()
        self.preview_note.setText(
            "预览会下载缺少的官方依赖并校验安装包。现有文件将在写入前备份。"
            if any(not p["local"] for p in packages)
            else "预览会检查文件、版本和冲突。确认安装前不会写入游戏目录。"
        )

    @staticmethod
    def file_size(length):
        return f"{length / 1048576:.1f} MB" if length >= 1048576 else f"{length / 1024:.1f} KB"

    def preview(self):
        conn = self.app.valid_connection()
        ws = self.app.ws
        self.events.hide()

        def show(changes):
            if self.app.connection() != conn:
                ws.plan = None
                self.sync()
                raise ValueError("模型参数已变更，请重新预览。")
            if not changes:
                self.dependencies()
                self.action_note.setText("插件和配置已是当前版本")
                self.app.toast("配置与插件均无变化")
                return
            updates = sum(c["action"] == "更新" for c in changes)
            self.model_files.reset((c["action"], c["file"], self.file_size(c["size"])) for c in changes)
            self.files_title.setText("文件改动预览")
            self.action_note.setText(f"新增 {len(changes) - updates} 份    ·    更新 {updates} 份")
            self.preview_note.setText(
                "核对游戏目录、接口和全部文件。安装前请退出游戏。"
                + ("本次安装会更新撤销记录。" if ws.undo else "")
            )
            self.prepare.hide()
            self.apply.show()

        self.app.run("准备 Unity 安装预览", lambda job: ws.preview(conn), show)

    def install(self):
        conn = self.app.valid_connection()
        ws = self.app.ws
        if not ws.plan:
            raise ValueError("请重新预览。")
        info = (
            f"将向下列目录写入 {len(ws.plan[0].changes)} 个文件。请先退出游戏。\n\n{ws.root}\n\n"
            f"运行时将把待译文本发往 {urlsplit(conn.route).netloc}，使用 {conn.model}。"
        )
        if ws.undo:
            info += "\n本次安装会替换上次撤销记录。"
        if not self.app.confirm("安装 Unity 翻译插件", info, "开始安装"):
            return

        def show(result):
            backup, saved = result
            self.sync()
            parts = ["接入完成，启动游戏后在这里刷新缓存。"]
            if backup:
                parts.append("原文件备份位置 " + backup)
            if not saved:
                parts.append("撤销记录未能写入本机，仅当前会话可以撤销。")
            self.events.setText("\n".join(parts))
            self.events.show()
            self.app.toast("已完成接入并校验文件")

        self.app.run("安装并校验插件", lambda job: ws.install(conn), show, on_error=lambda _: self.sync())

    def rollback(self):
        ws = self.app.ws
        if not ws.undo:
            raise ValueError("没有可用的撤销记录。")
        if not self.app.confirm(
            "撤销上次接入",
            f"核对并恢复上次安装涉及的 {len(ws.undo.applied)} 个文件。"
            f"改动过的文件会停止还原。请先退出游戏。\n\n{ws.root}",
            "撤销接入",
        ):
            return

        def show(_):
            self.sync()
            self.events.setText("已撤销上次接入。保留备份和翻译工程。")
            self.events.show()

        self.app.run("撤销 Unity 接入", lambda job: ws.rollback(), show)

    def import_ini(self):
        ws = self.app.ws
        path = self.app.pick("从 AutoTranslatorConfig.ini 导入", "插件配置 (*.ini)")
        if not path:
            return
        limit = 8 * 1024**2
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("配置超过 8 MiB。")
        entries = policy.read_sakura(raw)
        values = policy.from_ini(entries, current=ws.policy)
        changed = [key for key, value in values.items() if ws.policy[key] != value]
        if not changed:
            self.app.toast("未找到可更新的 Sakura 策略，已保留当前配置。")
            return
        info = "将更新本机工程中的 " + "、".join(changed) + "。\n"
        if "Dict" in changed:
            info += f"将以文件中的 {len(values['Dict'])} 条术语替换本工程的 {len(ws.terms)} 条术语。\n"
        info += "保留当前模型、地址和密钥。确认安装前不会写入游戏。"
        if not self.app.confirm("导入工程策略", info, "导入") or not self.app.terms.can_leave():
            return

        def finish(_):
            self.app.terms.bind_workspace(ws)
            self.app.strategy.bind_workspace(ws)
            self.app.options_changed("已导入本机工程，写入游戏前请重新预览")

        self.app.change_options(values, finish)

    def export_ini(self):
        ws = self.app.ws
        self.app.write_output("插件配置.ini", ws.ini(self.app.valid_connection()))

    def diagnose(self, manual=False):
        ws = self.app.ws
        path = (
            self.app.pick("选择游戏日志", "日志 (*.log *.txt)") if manual else cache.game_file(ws.game, "log")
        )
        if not path:
            return

        def show(items):
            text = "\n".join(f"{count} 次   {note}" for note, count in items)
            self.events.setText(text or "未发现已知错误。请进游戏核实插件是否正常加载。")
            self.events.show()
            self.area.ensureWidgetVisible(self.events)

        self.app.run("诊断本机日志", lambda job: cache.diagnose(cache.read_text(path)), show)
