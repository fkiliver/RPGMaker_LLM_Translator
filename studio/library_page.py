"""Project library and inspector. Selection is independent of the active translation."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QWidget, QStackedWidget

from Mtool import projects

from .icons import VIOLET
from .tables import Delegate, RowsModel, engine, when
from .widgets import (
    STRETCH,
    Elide,
    Page,
    Segment,
    Table,
    box,
    button,
    checkbox,
    choice,
    divider,
    edit,
    field,
    image_icon,
    label,
    memo,
    meter,
    panel,
    row,
    scroll,
)


class LibraryPage(Page):
    def __init__(self, app):
        super().__init__(app, "工程库", "管理游戏、翻译进度和校对记录")
        self.badge = label("0", "count")
        self.title_row.insertWidget(1, self.badge)
        self.add_button("打开文件", app.choose_file, "file", tip="MTool JSON、进度或 Unity TXT · Ctrl+O")
        self.add_button("添加游戏", app.choose_folder, "add", tip="选择一个游戏或导出目录")
        self.add_button("扫描游戏库", app.choose_library, "scan", "primary")
        self.cards, self.selected, self.updating = [], None, False
        self.timer = QTimer(self, interval=650, singleShot=True)
        self.timer.timeout.connect(lambda: app.guard(self.save_inspector))
        self.stack = QStackedWidget()
        self.body.addWidget(self.stack, 1)

        library_view = QWidget()
        lay = box(library_view, horizontal=True, gap=15)
        self.stack.addWidget(library_view)
        self.host, listing = panel(margins=(1, 1, 1, 1), gap=0)
        lay.addWidget(self.host, 1)
        self.search = edit("搜索工程名、路径或备注", search=True)
        self.search.setMaximumWidth(360)
        self.filter = Segment({"all": "全部", "unity": "Unity", "rpg": "RPG"})
        self.state = choice(
            {
                "all": "全部状态",
                "active": "进行中",
                "alert": "待复核",
                "paused": "已暂停",
                "done": "已完成",
                "archive": "已归档",
            }
        )
        self.state.setFixedWidth(108)
        bar = row(self.search, self.filter, self.state, gap=10, margins=(14, 14, 14, 14))
        bar.setStretch(0, 1)
        listing.addLayout(bar)
        self.model = RowsModel(["工程名称", "状态", "进度", "最近更新"], self.cells)
        self.table = Table(self.model, 67)
        self.table.columns(STRETCH, 92, 125, 110)
        Delegate(self.table, badges=(1,), secondary=(3,), library=True)
        self.table.selectionModel().currentRowChanged.connect(self.select_current)
        self.table.enteredRow.connect(lambda: app.guard(self.open_selected))
        listing.addWidget(self.table, 1)
        self.no_match = label("没有匹配的工程，请调整筛选条件。", "hint")
        self.no_match.setAlignment(Qt.AlignCenter)
        self.no_match.setMinimumHeight(45)
        listing.addWidget(self.no_match)
        self.count = Elide("", "hint")
        refresh = self.bind(button("", "refresh", "flat", "刷新工程库"), self.reload)
        backup = self.bind(button("备份工程库", "disk", "flat"), app.backup)
        listing.addWidget(divider())
        listing.addLayout(row(self.count, backup, refresh, margins=(16, 6, 9, 6)))

        self.detail, right = panel(0, gap=0)
        lay.addWidget(self.detail)
        self.detail.setFixedWidth(290)
        content = QWidget()
        body = self.detail_body = box(content, gap=13, margins=(18, 18, 18, 16))
        right.addWidget(scroll(content), 1)
        body.addLayout(row(image_icon("folder", VIOLET), label("工程详情", "section"), None))
        body.addSpacing(2)
        self.name = label("", "headline", wrap=True)
        self.name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.name.setMaximumHeight(75)
        body.addWidget(self.name)
        self.engine = label("", "tag")
        self.last = Elide("", "hint")
        body.addLayout(row(self.engine, self.last))
        self.summary = label("", "hint", wrap=True)
        body.addWidget(self.summary)
        self.progress = meter()
        body.addWidget(self.progress)
        body.addWidget(divider())
        self.stage = choice({"auto": "自动跟随进度", "paused": "暂停此工程", "done": "标记为完成"})
        body.addLayout(field("工程状态", self.stage))
        self.note = memo("记录章节、待处理的问题…", height=91)
        body.addLayout(field("备注", self.note))
        self.pin, self.archive = checkbox("置顶"), checkbox("归档")
        body.addLayout(row(self.pin, self.archive, None, gap=20))
        self.saved = label("修改自动保存", "hint")
        body.addWidget(self.saved)
        body.addStretch()
        self.open = self.bind(button("打开工程", "arrow", "primary"), self.open_selected)
        self.open.setFixedHeight(38)
        right.addLayout(row(self.open, margins=(16, 8, 16, 15)))

        self.empty, vacant = panel(24, 12)
        self.stack.addWidget(self.empty)
        vacant.addStretch()
        vacant.addWidget(image_icon("library", VIOLET, 44), 0, Qt.AlignHCenter)
        vacant.addSpacing(4)
        vacant.addWidget(label("工程库为空", "headline"), 0, Qt.AlignHCenter)
        vacant.addWidget(
            label("选择游戏库目录，自动识别 Unity、RPG Maker 和 MTool。", "hint"), 0, Qt.AlignHCenter
        )
        vacant.addWidget(label("扫描只登记工程，不会修改游戏文件。", "hint"), 0, Qt.AlignHCenter)
        vacant.addSpacing(6)
        vacant.addLayout(
            row(
                None,
                self.bind(button("扫描游戏库", "scan", "primary"), app.choose_library),
                self.bind(button("添加游戏", "folder"), app.choose_folder),
                None,
            )
        )
        vacant.addStretch()
        self.note.textChanged.connect(self.changed)
        self.pin.toggled.connect(self.changed)
        self.archive.toggled.connect(self.changed)
        self.stage.currentIndexChanged.connect(self.changed)
        self.search.textChanged.connect(lambda *_: app.guard(self.filter_cards))
        self.filter.changed.connect(lambda *_: app.guard(self.filter_cards))
        self.state.currentIndexChanged.connect(lambda *_: app.guard(self.filter_cards))

    @staticmethod
    def cells(card):
        done, total = card["done"], card["total"]
        if total:
            progress = f"{done:,} / {total:,}"
        else:
            progress = "暂无缓存" if card["family"] == "unity" else "等待提取"
        return (
            f"{engine(card)}   /   {card['folder']}",
            "已归档" if card["archived"] else card["status"],
            progress,
            when(card["updated"]),
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self.width()
        self.table.verticalHeader().setDefaultSectionSize(56 if self.height() < 715 else 67)
        self.detail.setFixedWidth(248 if width < 978 else 286)
        self.table.setColumnHidden(3, width < 1015)
        self.table.setColumnHidden(2, width < 796)
        small = self.height() < 590
        self.note.setFixedHeight(58 if small else 91)
        self.detail_body.setSpacing(8 if small else 13)
        self.last.setVisible(width >= 915)
        self.saved.setVisible(not small)

    def changed(self, *_):
        if self.updating or not self.selected:
            return
        self.saved.setText("等待保存…")
        self.timer.start()

    def save_inspector(self):
        card = self.selected
        resort = card and (
            card["archived"] != self.archive.isChecked()
            or card["pinned"] != self.pin.isChecked()
            or card["stage"] != self.stage.currentData()
        )
        self.flush()
        if resort:
            self.reload(focus=card["id"])

    def update_progress(self, active):
        if not active:
            return
        for i, card in enumerate(self.model.items):
            if card["id"] == active["id"]:
                for key in (
                    "status",
                    "description",
                    "draft",
                    "done",
                    "total",
                    "alerts",
                    "failures",
                    "modified",
                    "updated",
                    "installed",
                    "exported",
                    "policy",
                ):
                    card[key] = active[key]
                self.model.notify(i, i)
                if self.selected is card:
                    self.describe_counts(card)
                break

    def describe_counts(self, card):
        self.summary.setText(card["description"])
        self.progress.setValue(round(100 * card["done"] / max(1, card["total"])))
        self.progress.setVisible(bool(card["total"]))

    def flush(self):
        if self.updating or not self.selected:
            return
        self.timer.stop()
        card = self.selected
        update = dict(
            pinned=self.pin.isChecked(),
            archived=self.archive.isChecked(),
            stage=self.stage.currentData(),
            note=self.note.toPlainText().strip(),
        )
        if len(update["note"]) > 500:
            raise ValueError("工程备注最多 500 字，请精简后再保存。")
        if any(card[key] != value for key, value in update.items()):
            try:
                saved = projects.edit(projects.ProjectEdit(id=card["id"], meta=card["meta"], **update))
            except ValueError:
                self.saved.setText("未保存 · 请保留备注并刷新")
                raise
            card.update(saved)
            self.model.notify()
            self.app.sync_cards(self.cards)
        self.saved.setText("已保存到本机")

    def reload(self, focus=None, reset=False):
        self.flush()
        self.cards = projects.catalog()
        self.app.sync_cards(self.cards)
        self.badge.setText(str(sum(not c["archived"] for c in self.cards)))
        self.stack.setCurrentIndex(0 if self.cards else 1)
        if reset:
            self.updating = True
            self.search.clear()
            self.filter.select("all")
            self.state.setCurrentIndex(0)
            self.updating = False
        self.filter_cards(focus)

    def filter_cards(self, focus=None):
        if self.updating:
            return
        self.flush()
        if focus is None and self.selected:
            focus = self.selected["id"]
        text = self.search.text().strip().casefold()
        family, status = self.filter.value, self.state.currentData()

        def included(c):
            if c["archived"] != (status == "archive") or family not in ("all", c["family"]):
                return False
            if status == "alert" and not (c["alerts"] or c["failures"]):
                return False
            if status in ("done", "paused") and c["stage"] != status:
                return False
            if status == "active" and (c["stage"] != "auto" or not c["opened"]):
                return False
            return text in " ".join((c["name"], c["folder"], c["note"], engine(c))).casefold()

        cards = [c for c in self.cards if included(c)]
        self.updating = True
        self.model.reset(cards)
        self.selected = None
        self.updating = False
        self.no_match.setVisible(not cards)
        self.count.setText(f"显示 {len(cards)} 项   ·   双击或按 Enter 打开")
        self.detail.setVisible(bool(cards))
        if cards:
            index = next((i for i, c in enumerate(cards) if c["id"] == focus), 0)
            self.table.selectRow(index)
            if not self.selected:
                self.select_current()

    def select_current(self, *_):
        if self.updating:
            return
        pos = self.table.currentIndex().row()
        if not 0 <= pos < len(self.model.items):
            return
        if not self.app.guard(self.flush):
            self.updating = True
            if self.selected in self.model.items:
                self.table.selectRow(self.model.items.index(self.selected))
            self.updating = False
            return
        self.selected = card = self.model.items[pos]
        self.updating = True
        self.name.setText(card["name"])
        self.name.setToolTip(card["name"])
        self.engine.setText(engine(card))
        self.last.setText("上次打开  " + when(card["opened"]) if card["opened"] else "尚未打开")
        self.describe_counts(card)
        self.stage.setCurrentIndex(self.stage.findData(card["stage"]))
        self.pin.setChecked(card["pinned"])
        self.archive.setChecked(card["archived"])
        self.note.setPlainText(card["note"])
        self.saved.setText("修改自动保存")
        self.open.setText("继续工程" if card["opened"] else "打开工程")
        self.updating = False

    def open_selected(self):
        self.flush()
        if self.selected:
            self.app.open_card(self.selected)
