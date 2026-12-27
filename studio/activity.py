"""Task history and in-window review of pending changes."""

from datetime import datetime

from PySide6.QtCore import Qt

from .icons import VIOLET
from .tables import Delegate, RowsModel, ReviewRows
from .widgets import (
    STRETCH,
    Elide,
    Page,
    Table,
    blocked,
    button,
    choice,
    divider,
    edit,
    image_icon,
    label,
    memo,
    panel,
    row,
)


class ActivityPage(Page):
    def __init__(self, app):
        super().__init__(app, "任务记录", "只显示本次运行的操作和结果，不保存请求内容或密钥")
        self.add_button("返回工作区", app.resume, "back")
        frame, layout = panel((1, 1, 1, 1), 0)
        self.body.addWidget(frame, 1)
        self.model = RowsModel(["时间", "任务", "状态", "结果"], lambda item: item)
        self.table = Table(self.model, 45)
        self.table.columns(90, 184, 100, STRETCH)
        Delegate(self.table, badges=(2,), secondary=(0,))
        layout.addWidget(self.table)
        self.empty = label("还没有任务记录", "hint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setMinimumHeight(60)
        layout.addWidget(self.empty)
        layout.addWidget(divider())
        self.detail = memo(height=85, kind="source")
        self.detail.setReadOnly(True)
        layout.addLayout(row(self.detail, margins=12))
        self.table.selectionModel().currentRowChanged.connect(self.focus_row)

    def focus_row(self, *_):
        i = self.table.currentIndex().row()
        if i >= 0:
            self.detail.setPlainText(self.model.items[i][-1])

    def add(self, title, status, text):
        now = datetime.now().strftime("%H:%M:%S")
        self.empty.hide()
        self.model.reset([(now, title, status, text)] + self.model.items[:249])
        self.table.selectRow(0)


class InspectPage(Page):
    """One reusable native preview for trial translations, memory matches and replacements."""

    def __init__(self, app):
        super().__init__(app, "更改预览")
        self.back = self.add_button("返回校对", self.cancel, "back")
        self.accept = self.add_button("应用修改", self.commit, "ok", "primary")
        self.find = edit("在现有译文中查找")
        self.replace = edit("替换为")
        self.check = self.bind(button("预览替换", "search", "soft"), self.compute)
        self.tools, tools = panel(12, 9, horizontal=True)
        tools.addWidget(self.find, 1)
        tools.addWidget(self.replace, 1)
        tools.addWidget(self.check)
        self.body.addWidget(self.tools)
        self.notes = memo(kind="source", height=74)
        self.notes.setReadOnly(True)
        self.notes.hide()
        self.body.addWidget(self.notes)
        self.find.textChanged.connect(self.invalidate)
        self.replace.textChanged.connect(self.invalidate)
        self.find.returnPressed.connect(lambda: self.app.guard(self.compute))
        self.replace.returnPressed.connect(lambda: self.app.guard(self.compute))
        sheet, left = panel((1, 1, 1, 1), 0)
        self.body.addWidget(sheet, 1)
        self.search = edit("在预览中查找", search=True)
        self.filter = choice(
            {
                "all": "全部条目",
                "新增": "新增术语",
                "冲突": "译名或设置冲突",
                "歧义": "全半角歧义",
                "一致": "与现有相同",
            }
        )
        self.filter.setFixedWidth(156)
        self.bar, bar = panel((13, 11, 13, 11), 8, "paper", True)
        self.mark = self.bind(button("勾选当前", kind="mini"), lambda: self.choose(True))
        self.unmark = self.bind(button("取消当前", kind="mini"), lambda: self.choose(False))
        bar.addWidget(self.search, 1)
        bar.addWidget(self.filter)
        bar.addWidget(self.mark)
        bar.addWidget(self.unmark)
        left.addWidget(self.bar)
        self.model = ReviewRows()
        self.model.selectionChanged.connect(self.selection_changed)
        self.table = Table(self.model, 45)
        self.table.columns(62, STRETCH, STRETCH, STRETCH)
        Delegate(self.table)
        left.addWidget(self.table, 1)
        self.table.selectionModel().currentRowChanged.connect(self.focus_row)
        self.table.enteredRow.connect(self.toggle_row)
        left.addWidget(divider())
        self.line = Elide("选中一行查看完整内容", "field")
        left.addLayout(row(image_icon("file", VIOLET), self.line, margins=(15, 9, 15, 0)))
        self.detail = memo(kind="source", height=104)
        self.detail.setReadOnly(True)
        left.addLayout(row(self.detail, margins=(14, 10, 14, 14)))
        self.footer = label("应用后可以在校对页撤销。", "hint", wrap=True)
        self.body.addWidget(self.footer)
        self.changes = self.merge = None
        self.trial = False
        self.all_rows = []
        self.search.textChanged.connect(self.refilter)
        self.filter.currentIndexChanged.connect(self.refilter)

    def focus_search(self):
        if self.bar.isVisible():
            super().focus_search()
        elif self.tools.isVisible():
            self.find.setFocus()
            self.find.selectAll()

    def focus_row(self, *_):
        i = self.table.currentIndex().row()
        if 0 <= i < len(self.model.items):
            source, current, updated = self.model.items[i]
            detail = f"第 {i + 1} 条"
            if self.merge:
                detail += "    ·    " + self.merge.kinds[source]
            self.line.setText(detail)
            parts = [source, current or "（空）"]
            if not self.table.isColumnHidden(3):
                parts.append(updated or "（空）")
            self.detail.setPlainText("\n".join(parts))

    def cancel(self):
        destination = "terms" if self.merge else "editor"
        self.invalidate()
        self.app.go(destination)

    def invalidate(self, *_):
        self.changes = self.merge = None
        self.model.selected.clear()
        self.model.allowed.clear()
        self.all_rows = []
        self.accept.setEnabled(False)
        self.model.reset([])
        self.detail.clear()
        self.notes.clear()
        self.notes.hide()
        self.line.setText("选中一行查看完整内容")
        self.bar.hide()

    def begin(self, title, description, *, replace=False, merge=None):
        self.heading.setText(title)
        self.caption.setText(description)
        self.invalidate()
        self.merge = merge
        self.back.setText("返回词表" if merge else "返回校对")
        self.trial = False
        self.tools.setVisible(replace)
        self.table.setColumnHidden(0, True)
        self.table.setColumnHidden(3, False)
        self.model.columns[2:] = ["原有词条", "导入词条"] if merge else ["现有译文", "拟采用译文"]
        self.model.headerDataChanged.emit(Qt.Horizontal, 2, 3)
        self.accept.show()
        self.accept.setText("应用修改")
        self.footer.setText("核对修改后一次应用。可在校对页撤销。")
        self.app.go("inspect")

    def history(self, pairs, notes=None):
        self.begin("上文预览", "按当前策略和剧情分段选择历史，未向模型发送请求")
        if notes:
            self.notes.setPlainText("原文命中的剧情记忆\n" + "\n".join(f"{k}   ·   {v}" for k, v in notes.items()))
            self.notes.show()
        self.accept.hide()
        self.table.setColumnHidden(3, True)
        self.model.reset([(src, dst, "") for src, dst in pairs])
        self.table.selectRow(0)
        self.footer.setText(f"共 {len(pairs)} 条上文。多行对白会在翻译时进一步分行选取。")

    def preview(self, title, changes, *, trial=False):
        self.begin(title, f"已准备 {len(changes)} 条译文，确认后更新当前工程")
        self.trial = trial
        self.show_changes(changes)

    def merge_terms(self, plan):
        counts = list(plan.kinds.values())
        subtitle = f"新增 {len(plan.added)}    ·    冲突 {counts.count('冲突')}    ·    歧义 {counts.count('歧义')}    ·    一致 {counts.count('一致')}"
        self.begin("合并术语表", subtitle, merge=plan)
        self.footer.setText(
            "默认只选新增项。冲突项须逐条勾选，保留原文的现有写法。全半角对应多个词条时自动跳过。"
        )
        self.show_changes(plan.changes)

    def show_changes(self, changes):
        self.changes = changes
        self.model.allowed = set(changes)
        self.model.selected = self.merge.added if self.merge else set(changes)
        if self.merge:
            self.all_rows = self.merge.rows
        else:
            doc = self.app.ws.document
            self.all_rows = [(s, doc.data[s] or "", v) for s, v in changes.items()]
        with blocked(self.filter), blocked(self.search):
            self.filter.setCurrentIndex(0)
            self.search.clear()
        self.bar.setVisible(not self.trial and bool(self.all_rows))
        self.filter.setVisible(bool(self.merge))
        self.mark.setText("勾选当前新增" if self.merge else "勾选当前")
        self.table.setColumnHidden(0, self.trial)
        self.refilter()
        self.selection_changed()

    def refilter(self, *_):
        query = self.search.text().strip().casefold()
        kind = self.filter.currentData()
        items = [
            r
            for r in self.all_rows
            if (not self.merge or kind == "all" or self.merge.kinds[r[0]] == kind)
            and (not query or any(query in part.casefold() for part in r))
        ]
        self.model.reset(items)
        self.detail.clear()
        self.line.setText("未找到匹配条目" if not items else "选中一行查看完整内容")
        if items:
            self.table.selectRow(0)

    def toggle_row(self):
        index = self.table.currentIndex()
        if index.isValid() and not self.table.isColumnHidden(0):
            first = self.model.index(index.row(), 0)
            value = Qt.Unchecked if first.data(Qt.CheckStateRole) == Qt.Checked else Qt.Checked
            self.model.setData(first, value, Qt.CheckStateRole)

    def choose(self, add):
        visible = {r[0] for r in self.model.items}
        if add:
            self.model.selected.update(visible & (self.merge.added if self.merge else self.model.allowed))
        else:
            self.model.selected.difference_update(visible)
        self.model.notify()
        self.selection_changed()

    def selection_changed(self):
        count = len(self.model.selected)
        self.accept.setEnabled(count > 0)
        verb = "合并" if self.merge else "应用"
        self.accept.setText("采用译文" if self.trial else f"{verb} {count:,} 条")

    def start_replace(self):
        self.find.clear()
        self.replace.clear()
        self.begin(
            "查找与替换", "逐字匹配当前文件的全部译文，自动跳过破坏结构、专名或数字条件的修改", replace=True
        )
        self.find.setFocus()

    def compute(self):
        from .quality import audit

        before, after = self.find.text(), self.replace.text()
        if not before or before == after:
            raise ValueError("请填写不同的查找和替换内容。")
        doc = self.app.ws.document

        def run(job):
            changes, skipped = {}, 0
            for source, text in doc.data.items():
                if not text or before not in text:
                    continue
                target = text.replace(before, after)
                if not target.strip() or audit(source, target, doc.glossary)[0]:
                    skipped += 1
                else:
                    changes[source] = target
            return changes, skipped

        def show(result):
            if (self.find.text(), self.replace.text()) == (before, after):
                self.show_changes(result[0])
                self.footer.setText(
                    f"可修改 {len(result[0])} 条，跳过 {result[1]} 条。应用后可在校对页撤销。"
                )

        self.app.run("预览替换", run, show)

    def commit(self):
        if not self.changes or not self.model.selected:
            return
        selected = self.model.selected
        if self.merge:
            replaced = len(selected - self.merge.added)
            if replaced and not self.app.confirm(
                "覆盖已有词条", f"将替换 {replaced} 个原有词条及其备注、锁定设置。", "确认合并"
            ):
                return
            self.app.terms.commit(self.merge.apply(self.app.ws.terms, selected))
            return
        editor = self.app.editor
        approved = {s: value for s, value in self.changes.items() if s in selected}
        editor.apply(approved)
        if self.trial:
            src = next(iter(approved))
            if not editor.doc.unity and editor.doc.data[src] == src:
                editor.doc.set(src, src, True)
        self.app.flush()
        self.app.toast(f"已采用 {len(approved)} 条译文")
        editor.refilter()
        self.cancel()
