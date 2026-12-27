"""Shared bilingual table, inspector and live translation controls."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QSplitter, QStackedWidget, QWidget

from .icons import VIOLET
from .markup import annotate
from .quality import align
from .tables import Delegate, RowsModel
from .widgets import (
    STRETCH,
    Elide,
    Page,
    Table,
    action,
    blocked,
    box,
    button,
    choice,
    divider,
    edit,
    image_icon,
    label,
    memo,
    menu_button,
    meter,
    options,
    panel,
    restyle,
    row,
)


class EditorPage(Page):
    def __init__(self, app):
        super().__init__(app, "翻译校对")
        self.doc = self.current = None
        self.loading, self.undo_stack, self.pending_edit = False, [], None
        self.delayed = QTimer(self, singleShot=True, interval=130)
        self.delayed.timeout.connect(self.refilter)
        self.origin = choice()
        self.origin.setFixedWidth(168)
        self.origin.activated.connect(self.switch_source)
        self.toolbar.addWidget(self.origin)
        self.local, self.manual_menu = menu_button(
            "复用旧译", "copy", tip="直接使用本游戏目录中的 MTool 译文"
        )
        self.toolbar.addWidget(self.local)
        self.refresh = self.add_button("刷新缓存", lambda: app.reload_cache(), "refresh")
        self.more, self.extra_menu = menu_button("", "more", tip="导入旧译、查看上文和编辑操作")
        self.toolbar.addWidget(self.more)
        self.export, self.exports = menu_button("导出", "download")
        self.toolbar.addWidget(self.export)
        self.translate = self.add_button("翻译剩余", app.translate_pending, "play", "primary")
        self.stack = QStackedWidget()
        self.body.addWidget(self.stack, 1)
        page = QWidget()
        sheet = box(page, gap=0)
        self.stack.addWidget(page)
        split = self.split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(13)
        sheet.addWidget(split)

        self.sheet, listing = panel((1, 1, 1, 1), gap=0)
        split.addWidget(self.sheet)
        self.search = edit("搜索原文、译文或说话人", search=True)
        self.filter = choice()
        self.filter.setFixedWidth(132)
        self.next_alert = self.bind(button("", "alert", "flat", "下一处问题 · F8"), self.find_issue)
        listing.addLayout(row(self.search, self.filter, self.next_alert, margins=(12, 12, 8, 12), gap=7))
        self.search.textChanged.connect(lambda *_: self.delayed.start())
        self.filter.currentIndexChanged.connect(lambda *_: self.refilter())
        self.model = RowsModel(["序号", "原文   JA", "译文   ZH", "状态"], self.cells)
        self.table = Table(self.model, 43)
        self.table.columns(58, STRETCH, STRETCH, 92)
        Delegate(self.table, badges=(3,), secondary=(0,))
        self.table.selectionModel().currentRowChanged.connect(self.select_current)
        self.table.enteredRow.connect(lambda: self.target.setFocus())
        listing.addWidget(self.table, 1)
        self.none = label("未找到匹配条目，请更换筛选条件。", "hint")
        self.none.setAlignment(Qt.AlignCenter)
        self.none.setMinimumHeight(44)
        listing.addWidget(self.none)
        self.progress = meter()
        self.progress.setMaximumWidth(142)
        self.stats = Elide("", "hint")
        listing.addWidget(divider())
        listing.addLayout(row(self.stats, self.progress, margins=(14, 12, 14, 12)))

        self.inspector, right = panel((16, 15, 16, 15), gap=10)
        self.inspector.setMinimumWidth(320)
        split.addWidget(self.inspector)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        self.set_inspector_width(350)
        split.splitterMoved.connect(self.moved_inspector)
        self.title = Elide("编辑译文", "section")
        self.prev = self.bind(button("", "back", "flat", "上一条 · Alt+↑"), lambda: self.step(-1))
        self.next = self.bind(button("", "right", "flat", "下一条 · Alt+↓"), lambda: self.step(1))
        right.addLayout(row(self.title, self.prev, self.next, gap=4))
        self.info = Elide("日文原文", "field")
        self.term = self.bind(button("添加术语", "add", "mini"), self.add_term)
        self.tags = []
        self.insert, self.markers = menu_button(
            "插入标记", kind="mini", tip="从原文选择一个标记，插入到译文光标处"
        )
        self.markers.aboutToShow.connect(self.list_markers)
        self.insert.hide()
        right.addLayout(row(self.info, self.insert, self.term, gap=6))
        self.source = memo(kind="source")
        self.source.setReadOnly(True)
        right.addWidget(self.source, 3)
        self.keep = self.bind(button("保留原文", "copy", "mini"), self.keep_original)
        self.retry = self.bind(button("单句翻译", "bolt", "mini"), self.request_one)
        right.addLayout(row(label("中文译文", "field"), None, self.keep, self.retry, gap=6))
        self.target = memo("输入译文，或使用单句翻译…", kind="target")
        self.target.textChanged.connect(self.typed)
        right.addWidget(self.target, 4)
        self.report = label("", "hint", wrap=True)
        self.report.setMaximumHeight(82)
        right.addWidget(self.report)
        self.control = Elide("", "hint")
        right.addWidget(self.control)
        self.context_btn = self.bind(button("查看上文", "history", "flat"), self.context)
        self.undo = self.bind(button("", "undo", "flat", "撤销上次修改"), self.undo_edit)
        self.accept = self.bind(button("确认并下一条", "ok", "primary", "Ctrl+Enter"), self.confirm_row)
        right.addLayout(row(self.undo, self.context_btn, None, self.accept, gap=4))

        empty, vacant = panel()
        self.stack.addWidget(empty)
        vacant.addStretch()
        vacant.addWidget(image_icon("translate", VIOLET, 42), 0, Qt.AlignCenter)
        vacant.addWidget(label("等待游戏生成翻译缓存", "headline"), 0, Qt.AlignCenter)
        self.cache_note = label("", "hint", wrap=True)
        self.cache_note.setAlignment(Qt.AlignCenter)
        vacant.addWidget(self.cache_note)
        vacant.addLayout(
            row(
                None,
                self.bind(button("选择缓存文件", "file"), lambda: app.reload_cache(True)),
                self.bind(button("前往游戏接入", "plug", "primary"), lambda: app.go("unity")),
                None,
            )
        )
        vacant.addStretch()

    def set_inspector_width(self, width):
        self.preferred_width = max(320, width)
        self.split.setSizes([646, self.preferred_width])

    def moved_inspector(self, *_):
        self.preferred_width = self.split.sizes()[1]

    def bind_workspace(self, ws, *, reset=True):
        self.loading = True
        doc = self.doc = ws.document
        self.current = self.pending_edit = None
        self.delayed.stop()
        self.undo_stack.clear()
        self.stack.setCurrentIndex(0 if doc else 1)
        self.cache_note.setText(ws.cache_note)
        self.translate.setVisible(not ws.unity)
        self.refresh.setVisible(bool(ws.game))
        self.origin.setVisible(bool(ws.sources))
        self.manual_menu.clear()
        self.local.setVisible(ws.slot == "native" and bool(ws.info.get("manual")))
        if ws.slot == "native":
            for i, name in enumerate(ws.info.get("manual", [])):
                action(
                    self.manual_menu,
                    name.replace("&", "&&"),
                    lambda index=i: self.app.guard(lambda: self.app.reuse(manual=index)),
                    "file",
                )
        options(self.origin, ws.sources, ws.slot)
        self.origin.setToolTip(ws.sources.get(ws.slot, ""))
        self.export.setEnabled(bool(doc))
        self.more.setEnabled(bool(doc))
        self.extra_menu.clear()
        self.exports.clear()
        if reset:
            self.search.clear()
        if not doc:
            self.caption.setText("Unity · 尚无可校对的译文")
            self.model.reset([])
            self.loading = False
            return
        self.keep.setText("复制原文" if doc.unity else "保留原文")
        self.context_btn.setVisible(not doc.unity)
        if doc.unity:
            source = "默认缓存" if doc.key else "独立缓存"
            if ws.game:
                action(
                    self.extra_menu,
                    "另选缓存文件…",
                    lambda: self.app.guard(lambda: self.app.reload_cache(True)),
                    "folder",
                )
            action(
                self.exports,
                "校对补丁 TXT…",
                lambda: self.app.guard(lambda: self.app.export_doc("cache")),
                "download",
            )
        else:
            source = "原生数据" if ws.slot == "native" else "MTool 文本"
            action(self.extra_menu, "复用整段中的单行…", lambda: self.app.guard(self.app.fragments), "copy")
            action(
                self.extra_menu,
                "先译整段，暂缓重复单行…",
                lambda: self.app.guard(lambda: self.app.fragments(True)),
                "play",
            )
            if doc.has_previous:
                action(
                    self.extra_menu,
                    "从上一版工程复用…",
                    lambda: self.app.guard(lambda: self.app.reuse(True)),
                    "history",
                )
            if ws.slot == "native":
                action(
                    self.exports,
                    "游戏补丁 ZIP…",
                    lambda: self.app.guard(lambda: self.app.export_doc("patch")),
                    "download",
                )
            action(
                self.exports,
                "译文 JSON…",
                lambda: self.app.guard(lambda: self.app.export_doc("json")),
                "file",
            )
        action(
            self.exports,
            "另存进度 JSON…",
            lambda: self.app.guard(lambda: self.app.export_doc("progress")),
            "save",
        )
        action(self.extra_menu, "分析当前筛选结果…",
               lambda: self.app.guard(lambda: self.app.assistant.open_task("terms", "visible")), "spark")
        action(self.extra_menu, "向当前场景提问…",
               lambda: self.app.guard(lambda: self.app.assistant.open_task(scope="scene", chat=True)), "search")
        self.extra_menu.addSeparator()
        action(self.extra_menu, "导入旧译并复用…", lambda: self.app.guard(self.app.reuse), "upload")
        action(self.extra_menu, "按锁定词表统一说话人…", lambda: self.app.guard(self.app.speakers), "book")
        action(self.extra_menu, "还原此条原始译文", lambda: self.app.guard(self.reset_row), "undo")
        action(self.extra_menu, "查找与替换…", lambda: self.app.guard(self.app.replace_text), "edit")
        action(
            self.exports,
            "待复核清单 JSON…",
            lambda: self.app.guard(lambda: self.app.export_doc("report")),
            "alert",
        )
        kinds = {
            "all": "全部条目",
            "pending": "待校对" if doc.unity else "待翻译",
            "issues": "需要复核",
            "error": "必须修正",
            "markup": "控制符与换行",
            "names": "专名与术语",
            "numbers": "数字与条件",
            "kana": "残留假名",
            "width": "超出参考行宽",
            "quotes": "对白引号",
            "modified": "有改动",
            "checked": "已确认",
            "done": "已完成",
        }
        if not doc.unity:
            kinds.update({"failed": "翻译失败", "skip": "无需翻译"})
        options(self.filter, kinds)
        self.description = source
        if not doc.key:
            self.description += " · 临时文件，请另存"
        if doc.skipped:
            self.description += f" · 已跳过 {doc.skipped} 条规则或重复项"
        if doc.old_cache_keys:
            self.description += f" · {len(doc.old_cache_keys)} 条旧记录与新缓存不符"
        self.loading = False
        self.refilter(doc.resume())
        self.set_busy(bool(self.app.busy))

    def cells(self, key):
        data = self.doc
        return (str(data.index[key] + 1), key, data.data[key] or "—", data.rows[key].status)

    def switch_source(self, index):
        ws = self.app.ws
        slot = self.origin.itemData(index)
        self.origin.setCurrentIndex(self.origin.findData(ws.slot))
        if slot != ws.slot:
            self.app.guard(lambda: self.app.open_card(ws.card, slot=slot))

    def refilter(self, preferred=None):
        if self.loading or not self.doc:
            return
        self.delayed.stop()
        self.loading = True
        doc = self.doc
        query = self.search.text().casefold().strip()
        kind = self.filter.currentData()

        def matches(s):
            item = doc.rows[s]
            if query and not (
                query in s.casefold()
                or query in (doc.data[s] or "").casefold()
                or query in doc.speakers.get(s, "").casefold()
            ):
                return False
            if kind == "pending":
                return s in doc.required and not item.done
            if kind == "issues":
                return item.alert
            if kind == "error":
                return bool(item.errors)
            if kind in ("markup", "names", "numbers", "kana", "width", "quotes"):
                tags = {
                    "markup": ("反引号", "控制符", "标签", "资源路径", "调用", "换行", "标记"),
                    "names": ("专名", "术语", "称呼", "译名", "说话人"),
                    "numbers": ("数字", "百分比", "比例"),
                    "kana": ("假名",),
                    "width": ("行宽",),
                    "quotes": ("引号",),
                }
                return any(
                    tag in detail.split(" · ")[0] for tag in tags[kind] for detail in item.errors + item.hints
                )
            if kind == "failed":
                return s in doc.failures
            if kind == "modified":
                return item.modified
            if kind == "checked":
                return s in doc.checked
            if kind == "skip":
                return s not in doc.required
            if kind == "done":
                return item.done
            return True

        keys = doc.keys if not query and kind == "all" else [s for s in doc.keys if matches(s)]
        keep = self.current if preferred is None else preferred
        index = max(0, self.table.currentIndex().row())
        self.model.reset(keys)
        self.none.setVisible(not keys)
        self.inspector.setEnabled(bool(keys))
        if keys:
            self.table.selectRow(keys.index(keep) if keep in keys else min(index, len(keys) - 1))
        self.loading = False
        self.select_current()
        self.summary()

    def summary(self):
        doc = self.doc
        if not doc:
            return
        stat = doc.stats()
        total, done = stat["total"], stat["done"]
        task = "已校" if doc.unity else "已译"
        self.caption.setText(f"{self.description}   ·   {task} {done:,} / {total:,}")
        self.stats.setText(
            f"显示 {len(self.model.items):,} 条    ·    待复核 {doc.counts['alerts']:,}    ·    "
            f"已改动 {doc.counts['modified']:,}"
        )
        self.progress.setValue(round(100 * done / max(total, 1)))
        self.next_alert.setEnabled(bool(doc.counts["alerts"]))
        self.undo.setEnabled(bool(self.undo_stack) and not self.app.busy)
        if not doc.unity:
            self.translate.setEnabled(bool(doc.counts["pending"]) and not self.app.busy)
            self.translate.setText(
                f"翻译剩余  {doc.counts['pending']:,}" if doc.counts["pending"] else "翻译完成"
            )

    def select_current(self, *_):
        if self.loading or not self.doc:
            return
        i = self.table.currentIndex().row()
        src = self.model.items[i] if 0 <= i < len(self.model.items) else None
        self.pending_edit = None
        self.current = src
        self.source.setPlainText(src or "")
        with blocked(self.target):
            self.target.setPlainText(self.doc.data.get(src) or "")
        self.describe()

    def describe(self):
        src, doc = self.current, self.doc
        if src is None or not doc:
            self.title.setText("未选择条目")
            self.info.setText("日文原文")
            self.report.clear()
            self.control.setText("")
            self.insert.hide()
            return
        item = doc.rows[src]
        number = doc.index[src] + 1
        self.title.setText(f"第 {number:,} 条    ·    {item.status}")
        self.info.setText("原文   " + doc.speakers.get(src, "日语"))
        problems = item.errors + item.hints
        if problems:
            restyle(self.report, "warning" if not item.errors else "danger")
            self.report.setText("   /   ".join(problems)[:120])
            self.report.setToolTip("\n".join(problems))
        else:
            restyle(self.report, "hint")
            self.report.setToolTip("")
            self.report.setText(
                "未发现校验问题" if item.done or doc.unity else "编辑后自动检查控制符、数字和专名"
            )
        self.tags, terms = annotate(self.source, self.target, doc.glossary)
        self.insert.setVisible(bool(self.tags))
        missing = sum(absent for _, absent in self.tags)
        self.insert.setText(f"缺 {missing} 个标记  ▾" if missing else "插入标记  ▾")
        tokens = [piece for piece, _ in self.tags]
        self.control.setText("   ·   ".join(terms + (["控制符   " + "   ".join(tokens)] if tokens else [])))
        self.control.setVisible(bool(terms or tokens))
        self.keep.setText(
            "复制原文"
            if doc.unity
            else "恢复待译"
            if src in doc.checked and doc.data[src] == src
            else "保留原文"
        )
        self.accept.setEnabled(not self.app.busy and bool((doc.data[src] or "").strip()) and not item.errors)
        self.retry.setEnabled(not self.app.busy and src in doc.required)
        self.retry.setText("单句重译" if doc.data[src] else "单句翻译")

    def list_markers(self):
        self.markers.clear()
        for i, (piece, missing) in enumerate(self.tags, 1):
            sample = piece.replace("\n", " ↵ ").replace("\t", " ").replace("&", "&&")
            sample = self.fontMetrics().elidedText(sample, Qt.ElideRight, 300)
            title = f"{i}     {sample}" + ("      ·  译文缺少" if missing else "")
            action(self.markers, title, lambda text=piece: self.insert_piece(text))

    def insert_piece(self, piece):
        if self.app.busy or self.current is None:
            return
        self.target.insertPlainText(piece)
        self.target.setFocus()

    def changed(self):
        self.model.notify()
        self.summary()
        self.describe()
        self.app.dirty()

    def remember(self, keys):
        self.undo_stack.append(
            [(s, self.doc.data[s], s in self.doc.checked, self.doc.failures.get(s)) for s in keys]
        )
        del self.undo_stack[:-60]

    def typed(self):
        if self.current is None or self.loading or self.app.busy:
            return
        if self.pending_edit != self.current:
            self.remember([self.current])
            self.pending_edit = self.current
        self.doc.set(self.current, align(self.current, self.target.toPlainText()))
        self.changed()

    def apply(self, changes, *, checked=False):
        if not changes:
            return
        self.remember(changes.keys())
        for src, target in changes.items():
            self.doc.set(src, target, checked)
        self.select_current()
        self.changed()

    def undo_edit(self):
        if self.undo_stack and not self.app.busy:
            last = self.undo_stack.pop()
            for source, value, ok, error in last:
                self.doc.set(source, value, ok, error)
            self.refilter(last[0][0])
            self.changed()

    def reset_row(self):
        if self.current is not None:
            self.apply({self.current: self.doc.original[self.current]})

    def keep_original(self):
        src = self.current
        if src is not None:
            undo = not self.doc.unity and self.doc.data[src] == src and src in self.doc.checked
            self.apply({src: "" if undo else src}, checked=not self.doc.unity and not undo)

    def request_one(self):
        if self.current is not None:
            self.app.retranslate(self.current)

    def context(self):
        if self.current is not None:
            self.app.show_history(self.current)

    def add_term(self):
        selected = self.source.textCursor().selectedText().strip()
        if self.current is not None:
            self.app.start_term(selected or self.current, self.target.textCursor().selectedText().strip())

    def step(self, direction):
        if self.current is not None:
            position = self.table.currentIndex().row() + direction
            if 0 <= position < len(self.model.items):
                self.table.selectRow(position)

    def find_issue(self):
        if not self.doc or not self.doc.counts["alerts"]:
            return
        keys = self.doc.keys
        start = self.doc.index.get(self.current, -1) + 1
        for i in range(len(keys)):
            key = keys[(start + i) % len(keys)]
            if self.doc.rows[key].alert:
                with blocked(self.filter), blocked(self.search):
                    self.filter.setCurrentIndex(self.filter.findData("issues"))
                    self.search.clear()
                self.refilter(key)
                return

    def confirm_row(self):
        if self.current is None or self.app.busy or not self.accept.isEnabled():
            return
        src = self.current
        pos = self.table.currentIndex().row()
        self.apply({src: self.doc.data[src]}, checked=True)
        if self.filter.currentData() == "all" and not self.search.text().strip():
            self.step(1)
        else:
            self.refilter()
            if src == self.current and pos < len(self.model.items) - 1:
                self.step(1)
        self.target.setFocus()

    def set_busy(self, busy):
        for widget in (
            self.export,
            self.more,
            self.keep,
            self.retry,
            self.term,
            self.insert,
            self.accept,
            self.origin,
            self.local,
            self.refresh,
            self.context_btn,
            self.translate,
        ):
            widget.setDisabled(busy)
        self.target.setReadOnly(busy)
        self.summary()
        self.describe()
        if not self.doc:
            self.export.setDisabled(True)
            self.more.setDisabled(True)
