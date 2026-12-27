"""Reusable task instructions only. This dialog never opens a project or runs analysis."""

import json
import re
import unicodedata

from PySide6.QtCore import QLockFile, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QMessageBox, QWidget

from Mtool import projects
from Mtool.task_file import atomic_write, unique_keys

from .harness.planner import _PATH
from .harness.store import _PRIVATE
from .icons import VIOLET
from .tables import Delegate, RowsModel
from .widgets import (
    STRETCH,
    Elide,
    Table,
    blocked,
    box,
    button,
    edit,
    field,
    image_icon,
    label,
    memo,
    panel,
    restyle,
    row,
)

_BUILTINS = {
    "提取专有术语": (
        "只提取人名、地名、组织名、技能名和专有道具名，给出自然的简体中文候选译名。"
        "从日文逐字取名，去掉临时敬称和助词，排除普通物品、职业和菜单按钮。"
        "优先沿用人工确认的用词。同名异义时说明各自的语境，证据不足的候选暂不锁定。"
    ),
    "角色关系与称谓": (
        "只梳理角色关系和称谓。根据同一场景的日文对白，区分说话者、听话者和被谈及的人，"
        "记录谁在什么场合怎样称呼对方，留意自称和敬称随亲疏变化的用法。"
        "一次「お兄ちゃん」不能证明血缘。区分直接陈述和传闻，指代存疑时标明歧义。"
    ),
    "校对对白文体": (
        "只校对已译对白的语气和文体。结合前后句判断敬体、常体、迟疑与反讽，"
        "让简体中文保留原话的亲疏感、礼貌程度和节奏。"
        "只对明显的翻译腔或语体偏差提出最小修正，保留原有引号、停顿和换行。"
    ),
    "剧情与世界设定": (
        "只梳理剧情与世界设定。按场景记录会影响后文理解的地点归属、组织职责、物件用途和事件前提。"
        "区分已经发生的事实、条件分支和未证实的传闻。"
        "以原文中实际出现的日文专名为线索，每条记录一项有直接依据的事实。"
    ),
    "数字与条件边界": (
        "只核对已译条目的数字和触发条件。逐项比对金额、单位、次数、百分比和增减方向，"
        "分清「以上」「以下」包含本数，「未満」「超える」不包含本数。"
        "区分单次消耗与累计上限，保留变量和控制符，说明差异会怎样改变条件。"
    ),
    "漏译与主客体": (
        "只核对已译文本的漏译与误译。依据前后句判断省略的主语，尤其留意「くれる」「もらう」"
        "及使役、被动句中动作方向是否颠倒。逐项比对否定、双重否定、推测与转折。"
        "证据不足时保留原句，确有偏差时说明依据并给出最小修正。"
    ),
    "复核质量提示": (
        "只校对问题行。对照日文原文判断质量提示是否成立，重点核对占位符数量和顺序、变量参数、"
        "换行、缩进及日文残留。区分脚本标记和可见文字，原样保留控制符。"
        "只建议确实能消除问题的最小修正，略过误报。"
    ),
    "综合分析": (
        "综合分析日译中工程。先提取需要统一译名的专有术语，再梳理有原文依据的剧情设定与称谓，"
        "最后校对译文中的指代、肯否、漏译、数值条件和控制符。"
        "优先参考人工确认结果，保留已锁定用词。同名异义或分支不明时说明歧义，避免猜测。"
    ),
}
_MAX_CHARS = 1200
_MAX_BYTES = 1024 * 1024
_INVALID = "无法读取个人模板。请检查本机应用数据目录，仍可使用内置模板。"
_NOTICE = "使用模板只会填入任务指令，你可以继续修改。"
_SENSITIVE = re.compile(
    r"密钥|私钥|密码[:=\s]|api[ _-]?key|authorization|bearer\s+|access[ _-]?token|"
    r"(?:(?<![a-z])(?:key|token|secret|password|endpoint|model|project)|"
    r"工程(?:路径|目录|名称|编号)|模型(?:\s*id|名称|地址)|接口地址)\s*[:=]|"
    r"localhost(?![a-z0-9])|(?:\d{1,3}\.){3}\d{1,3}|::[0-9a-f]|(?:[0-9a-f]{1,4}:){4,}|"
    r"(?<![a-z0-9-])(?:[a-z0-9-]{1,63}\.)+[a-z]{2,63}(?![a-z0-9-])|[a-z0-9_-]{32,}"
)


def _fold(text):
    return unicodedata.normalize("NFKC", text).casefold()


def _checked(value, *, name=False):
    limit, title = (48, "模板名称") if name else (_MAX_CHARS, "任务指令")
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{title}需要 1 至 {limit} 个字符。")
    text = _fold(value)
    allowed = "" if name else "\t\r\n"
    if any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} and c not in allowed for c in text):
        raise ValueError(f"{title}中请勿使用隐藏字符或异常换行。")
    if _PRIVATE.search(text) or _PATH.search(text) or _SENSITIVE.search(text):
        raise ValueError("模板中请勿填写密钥、网址、路径、接口配置或工程数据。")
    return value.strip()


def _path():
    return projects.location().with_name("assistant-recipes.json")


def _read():
    path = _path()
    try:
        if projects._linked(path.parent) or projects._linked(path):
            raise ValueError
        if not path.exists():
            return {}
        if not path.is_file() or path.stat().st_size > _MAX_BYTES:
            raise ValueError
        doc = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
        if (
            not isinstance(doc, dict)
            or set(doc) != {"version", "templates"}
            or type(doc["version"]) is not int
            or doc["version"] != 1
            or not isinstance(doc["templates"], dict)
        ):
            raise ValueError
        seen = {_fold(key) for key in _BUILTINS}
        for key, text in doc["templates"].items():
            if _checked(key, name=True) != key or _fold(key) in seen or _checked(text) != text:
                raise ValueError
            seen.add(_fold(key))
        return doc["templates"]
    except (OSError, ValueError, RecursionError):
        raise ValueError(_INVALID) from None


def _change(previous, replacement):
    """Merge a single change under a short local lock, checking the selected revision."""
    if replacement is not None:
        name = _checked(replacement[0], name=True)
        instruction = _checked(replacement[1])
    path = _path()
    lock_path = path.with_suffix(".json.lock")
    lock = QLockFile(str(lock_path))
    try:
        if any(projects._linked(item) for item in (path.parent, path, lock_path)):
            raise ValueError(_INVALID)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not lock.tryLock(0):
            raise ValueError("个人模板暂时无法写入，请检查目录权限或稍后重试。")
        recipes = _read()
        if previous is not None:
            old, expected = previous
            if old not in recipes or recipes[old] != expected:
                raise ValueError("该模板已在其他窗口更改或删除。请刷新后重试。")
            del recipes[old]
        if replacement is not None:
            if _fold(name) in {_fold(key) for key in (*_BUILTINS, *recipes)}:
                raise ValueError("这个名称已经在使用，请换一个名称。")
            recipes = {name: instruction, **recipes}
        raw = json.dumps({"version": 1, "templates": recipes}, ensure_ascii=False, indent=2).encode()
        if len(raw) > _MAX_BYTES:
            raise ValueError("本机模板库已满，请先删除不用的个人模板。")
        atomic_write(path, raw)
        return recipes
    except OSError:
        raise ValueError("无法保存个人模板，请检查本机应用数据目录和写入权限。") from None
    finally:
        if lock.isLocked():
            lock.unlock()


def _window(dialog, title, width, height):
    dialog.setObjectName("canvas")
    dialog.setWindowTitle(title)
    dialog.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
    bounds = dialog.screen().availableGeometry()
    dialog.resize(min(width, bounds.width() - 36), min(height, bounds.height() - 72))
    return box(dialog, gap=12, margins=18)


class _Editor(QDialog):
    def __init__(self, parent, initial, previous=None):
        super().__init__(parent)
        self.previous = previous
        title = "编辑个人模板" if previous else "新建个人模板"
        root = _window(self, title, 538, 404)
        root.addLayout(row(image_icon("edit", VIOLET, 20), label(title, "headline"), None))
        root.addWidget(
            label(
                "只保存模板名称和任务指令，供本机各工程共用。请移除游戏原文、密钥和地址。", "hint", wrap=True
            )
        )
        self.name = edit("为这项任务取一个简短的名称")
        self.name.setText(previous[0] if previous else "")
        root.addLayout(field("模板名称", self.name))
        self.body = memo("说明要提取、梳理或校对的内容，以及应保留的格式。")
        self.body.setAccessibleName("任务指令")
        self.count = label("", "hint")
        root.addLayout(row(label("任务指令", "field"), None, self.count))
        root.addWidget(self.body, 1)
        self.notice = label("", "danger", wrap=True)
        self.cancel = button("取消")
        self.save = button("保存模板", "save", "primary")
        actions = row(self.notice, self.cancel, self.save)
        actions.setStretch(0, 1)
        root.addLayout(actions)
        self.cancel.clicked.connect(self.reject)
        self.save.clicked.connect(self.accept)
        self.body.textChanged.connect(self._changed)
        self.name.textChanged.connect(self._changed)
        self.body.setPlainText(initial)
        self._changed()
        self.name.setFocus()
        self.name.selectAll()

    def _changed(self):
        self.notice.clear()
        length = len(self.body.toPlainText())
        self.count.setText(f"{length} / {_MAX_CHARS}")
        restyle(self.count, "danger" if length > _MAX_CHARS else "hint")

    def accept(self):
        try:
            self.recipes = _change(self.previous, (self.name.text(), self.body.toPlainText()))
        except ValueError as exc:
            self.notice.setText(str(exc))
            return
        super().accept()


class RecipeDialog(QDialog):
    """On acceptance, return just the selected instruction to the caller."""

    def __init__(self, parent: QWidget, current: str):
        super().__init__(parent)
        self.instruction = ""
        self.personal = {}
        root = _window(self, "任务模板", 754, 562)
        self.count = label("", "count")
        self.create = button("保存当前指令" if current.strip() else "新建模板", "add", "soft")
        root.addLayout(
            row(image_icon("book", VIOLET, 21), label("任务模板", "headline"), self.count, None, self.create)
        )
        root.addWidget(
            label("个人模板保存在本机，所有工程共用。选择模板不会启动分析或更改模型设置。", "hint", wrap=True)
        )
        content = row(gap=12)
        root.addLayout(content, 1)
        frame, left = panel(1, 0)
        content.addWidget(frame, 4)
        self.search = edit("搜索名称或任务指令", search=True)
        self.search.setAccessibleName("搜索任务模板")
        self.refresh = button("", "refresh", "flat", "刷新个人模板")
        left.addLayout(row(self.search, self.refresh, gap=4, margins=10))
        self.model = RowsModel(
            ["模板名称", "来源"], lambda name: (name, "内置" if name in _BUILTINS else "个人")
        )
        self.table = Table(self.model, 39)
        self.table.setAccessibleName("任务模板列表")
        self.table.columns(STRETCH, 72)
        Delegate(self.table, badges=(1,))
        left.addWidget(self.table, 1)
        self.empty = label("没有匹配的模板", "hint", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        left.addWidget(self.empty, 1)
        frame, right = panel(15, 12)
        content.addWidget(frame, 6)
        self.title = Elide("", "section")
        self.origin = label("", "tag")
        right.addLayout(row(self.title, self.origin))
        self.preview = memo("选中模板后可在这里查看完整指令。", kind="source")
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("任务指令预览")
        right.addWidget(self.preview, 1)
        self.copy = button("另存副本", "copy")
        self.modify = button("编辑", "edit")
        self.remove = button("删除", "trash", "danger")
        right.addLayout(row(self.copy, None, self.modify, self.remove))
        self.notice = label(_NOTICE, "hint", wrap=True)
        self.cancel = button("取消")
        self.use = button("使用模板", "arrow", "primary")
        actions = row(self.notice, self.cancel, self.use)
        actions.setStretch(0, 1)
        root.addLayout(actions)

        self.cancel.clicked.connect(self.reject)
        self.use.clicked.connect(self.accept)
        self.search.textChanged.connect(self._filter)
        self.refresh.clicked.connect(self._reload)
        self.table.selectionModel().selectionChanged.connect(self._selection)
        self.table.enteredRow.connect(self.accept)
        self.create.clicked.connect(self._create)
        self.copy.clicked.connect(self._copy)
        self.modify.clicked.connect(self._edit)
        self.remove.clicked.connect(self._delete)
        QShortcut(QKeySequence.Find, self, self.search.setFocus)
        QShortcut(QKeySequence.New, self, self.create.click)
        self.current = ""
        self.current_error = ""
        if current.strip():
            try:
                self.current = _checked(current)
            except ValueError as exc:
                self.current_error = str(exc)
        self._reload()

    def _report(self, text, kind="hint"):
        restyle(self.notice, kind)
        self.notice.setText(text)

    def _reload(self):
        try:
            self.personal = _read()
        except ValueError:
            self.personal = {}
            self.create.setEnabled(False)
            self._report(_INVALID, "danger")
        else:
            self.create.setEnabled(True)
            self._report(_NOTICE)
        current = next((key for key, text in self._all().items() if text == self.current), None)
        self._filter(selected=self._selected() or current)

    def _all(self):
        return self.personal | _BUILTINS

    def _filter(self, *, selected=None):
        key = selected or self._selected()
        query = _fold(self.search.text().strip())
        rows = [name for name, text in self._all().items() if query in _fold(name + " " + text)]
        self.model.reset(rows)
        self.table.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.count.setText(f"{len(rows)} 条")
        if rows:
            self.table.selectRow(rows.index(key) if key in rows else 0)
        self._selection()

    def _selected(self):
        selected = self.table.selectionModel().selectedRows()
        return self.model.items[selected[0].row()] if selected else None

    def _selection(self):
        name = self._selected()
        editable = name in self.personal
        self.use.setEnabled(bool(name))
        self.copy.setEnabled(bool(name) and self.create.isEnabled())
        self.modify.setVisible(editable)
        self.remove.setVisible(editable)
        self.title.setText(name or "任务指令")
        self.origin.setVisible(bool(name))
        self.origin.setText("个人模板" if editable else "内置模板")
        self.preview.setPlainText(self._all().get(name, ""))

    def _create(self):
        if self.current_error:
            self._report(self.current_error, "danger")
            return
        self._editor(self.current)

    def _copy(self):
        name = self._selected()
        if name:
            self._editor(self._all()[name])

    def _edit(self):
        name = self._selected()
        if name in self.personal:
            self._editor(self.personal[name], (name, self.personal[name]))

    def _editor(self, initial, previous=None):
        dialog = _Editor(self, initial, previous)
        try:
            if dialog.exec() == QDialog.Accepted:
                self.personal = dialog.recipes
                with blocked(self.search):
                    self.search.clear()
                self._filter(selected=dialog.name.text().strip())
                self._report("已保存到本机，其他工程也可使用。", "good")
        finally:
            dialog.deleteLater()

    def _delete(self):
        name = self._selected()
        if name not in self.personal:
            return
        previous = (name, self.personal[name])
        prompt = QMessageBox(self)
        prompt.setWindowTitle("删除个人模板")
        prompt.setTextFormat(Qt.PlainText)
        prompt.setText(f"删除「{name}」？")
        prompt.setInformativeText("此模板将从本机所有工程的模板列表中移除，已填入的指令会保留。")
        remove = prompt.addButton("删除", QMessageBox.DestructiveRole)
        cancel = prompt.addButton("取消", QMessageBox.RejectRole)
        prompt.setDefaultButton(cancel)
        prompt.setEscapeButton(cancel)
        prompt.exec()
        confirmed = prompt.clickedButton() == remove
        prompt.deleteLater()
        if not confirmed:
            return
        try:
            self.personal = _change(previous, None)
        except ValueError as exc:
            self._report(str(exc), "danger")
            return
        self._filter()
        self._report("已从本机删除个人模板。", "good")

    def accept(self):
        name = self._selected()
        if name:
            self.instruction = self._all()[name]
            super().accept()

    def reject(self):
        self.instruction = ""
        super().reject()
