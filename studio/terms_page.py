"""Game-specific glossary with explicit locks, suggestions and conflict-safe imports."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from Mtool.game_folder import read_json
from Mtool.glossary import Glossary

from .documents import json_bytes
from .icons import VIOLET
from .merge import prepare
from .quality import candidates, name_examples
from .tables import Delegate, RowsModel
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
    options,
    panel,
    row,
    scroll,
)


class TermsPage(Page):
    def __init__(self, app):
        super().__init__(app, "术语表", "为当前工程统一人名、地名和特殊称呼")
        self.assist = self.add_button("智能提取", lambda: app.assistant.open_task(), "spark", "soft")
        self.add_button("导入", self.import_terms, "upload")
        self.add_button("导出", self.export_terms, "download")
        self.add_button("新建术语", self.new_term, "add", "primary")
        self.entries, self.suggestions, self.examples = {}, {}, {}
        self.loading = self.edited = False
        self.selected = None
        layout = row(gap=14)
        self.body.addLayout(layout, 1)
        sheet, left = panel((1, 1, 1, 1), 0)
        layout.addWidget(sheet, 1)
        self.search = edit("查找原文、译名或备注", search=True)
        self.tabs = Segment({"terms": "工程词表", "candidates": "候选专名"})
        left.addLayout(row(self.search, self.tabs, margins=(12, 12, 12, 12)))
        self.model = RowsModel(["原文", "译名", "匹配方式"], self.cells)
        self.table = Table(self.model, 48)
        self.table.columns(STRETCH, STRETCH, 106)
        Delegate(self.table, badges=(2,))
        self.table.selectionModel().currentRowChanged.connect(self.select_current)
        self.table.enteredRow.connect(lambda: self.dst.setFocus())
        left.addWidget(self.table, 1)
        self.hint = label("", "hint", wrap=True)
        self.hint.setMinimumHeight(44)
        self.hint.setAlignment(Qt.AlignCenter)
        left.addWidget(self.hint)
        left.addWidget(divider())
        self.stat = Elide("", "hint")
        self.find = self.bind(button("提取候选", "search", "flat"), self.suggest)
        left.addLayout(row(self.stat, self.find, margins=(14, 6, 12, 6)))

        self.inspector, outer = panel(0, 0)
        self.inspector.setFixedWidth(322)
        layout.addWidget(self.inspector)
        body = QWidget()
        outer.addWidget(scroll(body))
        form = box(body, gap=13, margins=18)
        self.title = label("添加术语", "section")
        form.addLayout(row(image_icon("book", VIOLET), self.title, None))
        self.src, self.dst = edit("如 ミカ"), edit("如 美嘉")
        self.note = edit("角色、场景或用法")
        form.addLayout(field("日文原文", self.src))
        form.addLayout(field("中文译名", self.dst))
        self.observed = choice()
        self.observed.activated.connect(self.choose_example)
        self.observed.hide()
        form.addWidget(self.observed)
        form.addLayout(field("备注", self.note))
        self.lock = checkbox("锁定译名")
        form.addWidget(self.lock)
        form.addWidget(
            label(
                "锁定后会在请求前保护该词，译后直接恢复指定写法。未锁定的词条用于提示模型。",
                "hint",
                wrap=True,
            )
        )
        self.intact = self.bind(button("按原样保留", "copy", "flat"), self.original)
        form.addLayout(row(self.intact, None))
        self.detail = label("", "hint", wrap=True)
        form.addWidget(self.detail)
        form.addStretch(1)
        self.delete = self.bind(button("", "trash", "danger", "移除此术语"), self.remove)
        self.cancel = self.bind(button("重置"), self.reset)
        self.save = self.bind(button("保存术语", "ok", "primary"), self.save_term)
        outer.addLayout(row(self.delete, self.cancel, self.save, margins=(16, 0, 16, 16)))
        self.search.textChanged.connect(lambda *_: self.refilter())
        self.tabs.changed.connect(self.tab_changed)
        for widget in (self.src, self.dst, self.note):
            widget.textEdited.connect(self.dirty)
            widget.returnPressed.connect(lambda: self.app.guard(self.save_term))
        self.lock.toggled.connect(self.dirty)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.inspector.setFixedWidth(292 if self.width() < 905 else 322)

    def dirty(self, *_):
        if not self.loading:
            self.edited = True
            self.detail.setText("此条编辑尚未保存")

    def can_leave(self):
        if self.edited and not self.app.confirm("术语尚未保存", "放弃右侧正在编辑的词条吗？", "放弃此条"):
            return False
        self.edited = False
        return True

    def bind_workspace(self, ws):
        self.loading = True
        self.edited = False
        self.search.clear()
        self.tabs.select("terms")
        self.entries, self.suggestions, self.examples = self.unpack(ws.terms), {}, {}
        self.find.setEnabled(bool(ws.document))
        self.caption.setText(
            "统一当前游戏中的译名 · 保存后重新预览并写入插件配置"
            if ws.game
            else "为当前工程统一人名、地名和特殊称呼"
        )
        self.loading = False
        self.new_term()

    @staticmethod
    def unpack(terms):
        return {t.src: t for t in Glossary.from_dict(terms).entries}

    def tab_changed(self, mode):
        if mode == "candidates" and not self.suggestions and self.app.ws.document:
            self.app.guard(self.suggest)
        else:
            self.refilter()

    def cells(self, src):
        if self.tabs.value == "candidates":
            return (src, "出现 " + str(self.suggestions.get(src, 0)) + " 次", "候选")
        term = self.entries.get(src)
        return (src, term.dst if term else "", "锁定" if term and term.lock else "提示")

    def refilter(self, prefer=None):
        if self.loading:
            return
        self.loading = True
        mode = self.tabs.value
        entries = self.suggestions if mode == "candidates" else self.entries
        query = self.search.text().strip().casefold()
        self.model.reset(
            s
            for s in entries
            if not query or query in (s if mode == "candidates" else entries[s].line()).casefold()
        )
        locked = sum(t.lock for t in self.entries.values())
        self.stat.setText(f"{len(self.entries):,} 个术语   ·   {locked:,} 个锁定")
        self.hint.setVisible(not self.model.items)
        self.hint.setText(
            "没有匹配项"
            if query
            else "暂无重复专名或说话人"
            if mode == "candidates"
            else "还没有术语。可从校对页选词添加，或从文本提取候选。"
        )
        if prefer in self.model.items:
            self.table.selectRow(self.model.items.index(prefer))
        self.loading = False

    def select_current(self, *_):
        pos = self.table.currentIndex().row()
        if self.loading or not 0 <= pos < len(self.model.items):
            return
        if not self.can_leave():
            self.refilter(self.selected)
            return
        src = self.model.items[pos]
        self.fill(src, "", self.tabs.value == "terms")
        if self.tabs.value == "candidates":
            self.lock.setChecked(True)
            self.dst.setFocus()

    def fill(self, src, dst, editing):
        self.loading = True
        self.selected = src if editing else None
        term = self.entries.get(src) if editing else None
        self.src.setText(src)
        self.dst.setText(term.dst if term else dst)
        choices = self.examples.get(src, [])
        if choices:
            options(self.observed, {"": "从现有译文中选择…", **{k: f"{k}   ·   {n} 次" for k, n in choices}})
        self.observed.setVisible(bool(choices))
        self.note.setText(term.info if term else "")
        self.lock.setChecked(term.lock if term else True)
        self.delete.setEnabled(bool(term))
        self.title.setText("编辑术语" if term else "添加术语")
        self.detail.setText("")
        self.loading = self.edited = False

    def choose_example(self, index):
        value = self.observed.itemData(index)
        if value:
            self.dst.setText(value)
            self.dirty()

    def new_term(self, src="", dst=""):
        if not self.can_leave():
            return
        self.tabs.select("terms")
        self.search.clear()
        self.refilter(src)
        self.fill(src, dst, src in self.entries)
        (self.dst if src else self.src).setFocus()

    def reset(self):
        self.fill(self.selected or "", "", bool(self.selected))

    def original(self):
        self.dst.setText(self.src.text())
        self.lock.setChecked(True)
        self.dirty()

    def save_term(self):
        src, dst, info = self.src.text().strip(), self.dst.text().strip(), self.note.text().strip()
        if not src or not dst:
            raise ValueError("请填写术语原文与译名。")
        terms = self.app.ws.terms.copy()
        if src in terms and self.selected != src:
            raise ValueError("原文已存在，请直接在词表中选择该条编辑。")
        if self.selected and src != self.selected:
            del terms[self.selected]
        terms[src] = [dst, info, "lock"] if self.lock.isChecked() else [dst, info] if info else dst
        self.commit(terms, src)

    def remove(self):
        if not self.selected or not self.app.confirm(
            "移除术语", f"从当前工程移除「{self.selected}」？", "移除"
        ):
            return
        terms = self.app.ws.terms.copy()
        del terms[self.selected]
        self.commit(terms)

    def commit(self, terms, selected=""):
        entries = self.unpack(terms)

        def finish(_):
            self.entries = entries
            self.edited = False
            self.suggestions = {k: n for k, n in self.suggestions.items() if k not in entries}
            self.new_term(selected)
            if self.app.ws.game:
                self.app.strategy.bind_workspace(self.app.ws)
            self.app.options_changed("术语已更新，已重新检查译文")
            if self.app.active == "inspect":
                self.app.inspect.cancel()

        self.app.change_options(terms, finish, terms=True)

    def suggest(self):
        ws = self.app.ws
        if not ws.document:
            raise ValueError("请先读取游戏文本或翻译缓存。")
        doc = ws.document

        def collect(_):
            names = candidates(doc.keys, doc.speakers, ws.terms)
            return names, name_examples(doc.data, names)

        def show(result):
            items, self.examples = result
            self.suggestions = dict(items)
            self.tabs.select("candidates")
            self.search.clear()
            self.refilter()
            self.app.toast(f"找到 {len(items)} 个候选 · 选择并确认后才加入词表")

        self.app.run("提取候选专名", collect, show)

    def export_terms(self):
        if not self.entries:
            raise ValueError("当前工程没有可导出的术语。")
        self.app.write_output("工程术语.json", json_bytes(self.app.ws.terms))

    def import_terms(self):
        if not self.can_leave():
            return
        path = self.app.pick("导入术语表", "术语表 (*.json)")
        if not path:
            return
        current = self.app.ws.terms
        self.app.run(
            "对比术语表", lambda _: prepare(current, read_json(path)[0]), self.app.inspect.merge_terms
        )
