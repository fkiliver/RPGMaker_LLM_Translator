"""Native workbench actions. Only explicit install/rollback writes into a game."""

from copy import copy
from pathlib import Path
import re
import sys

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QFileDialog, QMessageBox

from Mtool import projects
from Mtool.game_folder import plain
from Mtool.story_notes import select_notes
from Mtool.task_file import atomic_write
from desktop import translation_cache as cache

from .documents import Document, json_bytes, load_json
from .jobs import history, translate_one, translate_pending
from .workspace import Workspace, scan_folder


class Operations:
    """Uses the window's task runner; never starts an independent UI or game."""

    def confirm(self, title, text, verb="确定"):
        prompt = QMessageBox(self)
        prompt.setWindowTitle(title)
        prompt.setTextFormat(self.plain_text)
        prompt.setText(text)
        approve = prompt.addButton(verb, QMessageBox.AcceptRole)
        cancel = prompt.addButton("取消", QMessageBox.RejectRole)
        prompt.setDefaultButton(cancel)
        prompt.setEscapeButton(cancel)
        prompt.exec()
        return prompt.clickedButton() == approve

    def ask_save(self):
        if not self.ws:
            return True
        doc = self.ws.document
        if not self.assistant.can_leave():
            return False
        if self.terms.edited and not self.terms.can_leave():
            return False
        if self.strategy.edited:
            if not self.confirm("策略尚未保存", "放弃尚未保存的策略设置？", "放弃设置"):
                return False
            self.strategy.bind_workspace(self.ws)
        if not doc or doc.key:
            return True
        if not (doc.unsaved or self.ws.session_dirty):
            return True
        prompt = QMessageBox(self)
        prompt.setWindowTitle("临时文件有变更")
        prompt.setText("临时文件未自动写回。要把译文、术语和校对状态另存为进度副本吗？")
        save = prompt.addButton("另存副本", QMessageBox.AcceptRole)
        discard = prompt.addButton("放弃更改", QMessageBox.DestructiveRole)
        cancel = prompt.addButton("返回", QMessageBox.RejectRole)
        prompt.setDefaultButton(save)
        prompt.setEscapeButton(cancel)
        prompt.exec()
        if prompt.clickedButton() == save:
            return bool(self.export_doc("progress"))
        return prompt.clickedButton() == discard

    def pick(self, title, types, *, preset=False):
        initial = self.last_folder
        if preset and getattr(sys, "frozen", False):
            initial = str(Path(sys.executable).parent.parent)
        value, _ = QFileDialog.getOpenFileName(self, title, initial, types)
        if not value:
            return None
        self.last_folder = str(Path(value).parent)
        return Path(value)

    def choose_file(self):
        if self.busy:
            raise ValueError("请等待当前任务完成。")
        path = self.pick(
            "打开译文或进度", "文本与进度 (*.json *.txt);;MTool 与进度 (*.json);;Unity 缓存 (*.txt)"
        )
        if path:
            self.open_path(path)

    def choose_library(self):
        self.directory(False)

    def choose_folder(self):
        self.directory(True)

    def directory(self, single):
        if self.busy:
            raise ValueError("请等待当前任务完成。")
        folder = QFileDialog.getExistingDirectory(
            self,
            "选择游戏目录" if single else "选择游戏库根目录",
            self.last_folder,
            QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks,
        )
        if folder:
            self.last_folder = folder
            self.scan(Path(folder), single=single)

    def open_path(self, path):
        path = Path(path).absolute()
        if self.busy:
            raise ValueError("请等待当前任务完成。")
        if path.is_dir() or path.suffix.lower() == ".exe":
            self.scan(path if path.is_dir() else path.parent, single=True)
            return
        self.flush()
        if self.ask_save():
            self.run("打开文本", lambda job: Workspace.file(path), self.adopt)

    def scan(self, root, *, single=True):
        self.flush()

        def show(result):
            cards, one, note = result
            self.library.reload(cards[0]["id"] if cards else None, reset=True)
            self.go("library")
            if single and one:
                self.open_card(one)
            else:
                self.toast(note)

        self.run("扫描游戏目录", lambda job: scan_folder(root), show)

    def open_card(self, card, *, slot=None):
        if self.busy:
            raise ValueError("请等待当前任务完成。")
        self.flush()
        if not self.ask_save():
            self.sync_cards(self.library.cards)
            return

        def load(job):
            return Workspace.open(card, slot, bundle=self.bundle)

        self.run(
            "读取 Unity 游戏" if card["family"] == "unity" else "提取 RPG 文本",
            load,
            self.adopt,
            on_error=lambda _: self.sync_cards(self.library.cards),
        )

    def reopen_saved(self):
        if self.busy or not self.ws or not self.ws.card or not self.last_save_error:
            return
        if not self.confirm(
            "重新载入工程",
            "载入工程库的最新进度将放弃本窗口尚未保存的更改。如需保留，请先在翻译校对页导出进度副本。",
            "放弃更改并载入",
        ):
            return
        self.autosave.stop()
        self.library.flush()
        ws = self.ws
        self.run(
            "重新载入工程",
            lambda job: Workspace.open(ws.card, ws.slot or None, bundle=self.bundle),
            self.adopt,
        )

    def demo(self):
        if self.busy:
            raise ValueError("请等待当前任务完成。")
        self.flush()
        if not self.ask_save():
            return
        root = Path(__file__).resolve().parents[1] / "docs/examples"
        doc = Document(load_json(root / "story.json"))
        self.adopt(Workspace("星桥驿站 · 示例文本", document=doc))
        self.toast("示例在内存中打开，不会登记到工程库")

    def demo_assistant(self):
        if self.busy:
            raise ValueError("请等待当前任务完成。")
        self.flush()
        if not self.ask_save():
            return
        sample = Path(__file__).resolve().parents[1] / "docs/examples/assistant.json"
        doc = Document(load_json(sample))
        self.adopt(Workspace("星桥驿站 · 助手示例", document=doc))
        self.go("assistant")
        self.assistant.task.preset("terms" if self.assistant.mode.currentData() == "sakura" else "all")
        self.toast("示例在内存中打开。可先在本地检查术语、数字和变量，再试用分析模型。")

    def adopt(self, workspace, *, direct=False):
        self.ws = workspace
        self.last_save_error = ""
        self.autosave.stop()
        self.terms.bind_workspace(workspace)
        self.strategy.bind_workspace(workspace)
        self.editor.bind_workspace(workspace)
        self.assistant.bind_workspace()
        if workspace.game:
            self.unity.bind_workspace(workspace)
        self.sync_cards(projects.catalog())
        self.refresh_nav()
        self.go("unity" if workspace.game and not direct else "editor")
        self.toast(workspace.warning or f"已打开 {workspace.name}")

    def reload_cache(self, manual=False):
        ws = self.ws
        if not ws.game:
            return
        self.flush()
        if not self.ask_save():
            return
        path = self.pick("选择 Unity 翻译缓存", "XUnity 文本 (*.txt)") if manual else None
        if manual and not path:
            return

        def show(result):
            ws.document = result
            ws.cache_note = ""
            self.editor.bind_workspace(ws)
            self.assistant.bind_workspace()
            self.unity.show_cache()
            self.terms.find.setEnabled(True)
            self.go("editor")
            self.toast(f"已读取 {len(result.keys):,} 条缓存")

        self.run("刷新 Unity 缓存", lambda job: ws.load_cache(path), show)

    def backup(self):
        self.flush()
        target = self.destination("工程库备份.sqlite3")
        if target:
            self.output_safe(target)
            self.run(
                "备份工程库",
                lambda job: projects.backup(target),
                lambda _: self.toast("已验证工程库备份 · " + str(target)),
            )

    def destination(self, name):
        where = self.export_folder or QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        extension = Path(name).suffix
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name)
        chosen, _ = QFileDialog.getSaveFileName(
            self, "另存为", str(Path(where) / name), f"{extension[1:].upper()} 文件 (*{extension})"
        )
        if not chosen:
            return None
        path = Path(chosen)
        if path.suffix.lower() != extension.lower():
            raise ValueError("请保留导出文件扩展名 " + extension)
        self.export_folder = str(path.parent)
        return path

    def output_safe(self, path):
        if (
            path.exists()
            and (not plain(path) or not path.is_file())
            or path.is_symlink()
            or path.resolve() == projects.location().resolve()
        ):
            raise ValueError("请将副本保存到新的普通文件。")
        ws = self.ws
        if not ws:
            return
        if ws.document and ws.document.origin and path.resolve() == ws.document.origin.resolve():
            raise ValueError("请另选文件名，避免覆盖输入文件。")
        if ws.root and path.resolve().is_relative_to(ws.root.resolve()):
            raise ValueError("请将副本导出到游戏目录之外，避免覆盖原始数据。")

    def write_output(self, name, payload):
        path = self.destination(name)
        if not path:
            return False
        self.output_safe(path)
        atomic_write(path, payload)
        self.toast("已导出 · " + str(path))
        self.activity.add("导出文件", "成功", str(path))
        return True

    def export_doc(self, kind):
        ws, doc = self.ws, self.ws.document
        if not doc:
            raise ValueError("请先打开文本。")
        if self.busy:
            raise ValueError("请等待任务完成。")
        stem = Path(ws.name).stem[:80]
        names = {
            "json": stem + ".translated.json",
            "progress": stem + ".progress.json",
            "patch": stem + "-游戏补丁.zip",
            "cache": stem + "-校对补丁.txt",
            "report": stem + ".review.json",
        }

        def build():
            if kind == "patch":
                return ws.folder.overlay(doc.validated())
            if kind == "cache":
                return doc.patch()
            if kind == "progress":
                return doc.progress()
            if kind == "json":
                return json_bytes(doc.validated())
            return json_bytes(
                [
                    dict(
                        index=doc.index[src] + 1,
                        source=src,
                        text=doc.data[src],
                        errors=row.errors,
                        hints=row.hints,
                    )
                    for src, row in doc.rows.items()
                    if row.alert
                ]
            )

        def done(path):
            self.activity.add("导出文件", "成功", str(path))
            if kind != "report":
                if doc.key:
                    try:
                        self.save_project(exported=True)
                    except (ValueError, OSError):
                        self.toast("副本已导出 · 工程库仍未保存，请核对副本后重新载入", warning=True)
                        return
                elif kind == "progress":
                    doc.unsaved = False
                    self.ws.session_dirty = False
                    self.update_saved()
            self.toast("已导出 · " + str(path))

        path = self.destination(names[kind])
        if not path:
            return False
        self.output_safe(path)
        if kind == "progress" and not doc.key:
            # A close/switch confirmation must not continue until the result is safely on disk.
            atomic_write(path, build())
            done(path)
        else:

            def write(job):
                payload = build()
                atomic_write(path, payload)
                return path

            self.run("导出译文与进度", write, done)
        return True

    def valid_connection(self):
        try:
            return self.connection().validate()
        except ValueError:
            self.go("model")
            self.models.model.setFocus()
            raise

    def translate_pending(self, deferred=()):
        if self.busy or not self.ws or self.ws.unity:
            return
        self.flush()
        doc = self.ws.document
        if not doc.counts["pending"]:
            raise ValueError("没有待翻译的条目。")
        if doc.key and projects.read(*doc.key)["rev"] != doc.rev:
            raise projects.Conflict("另一窗口已更新工程，请重新打开后继续。")
        fn = translate_pending(doc, self.valid_connection(), deferred)

        def finish(result):
            errors, stopped = result
            self.flush()
            self.editor.refilter()
            self.toast(
                ("已停止" if stopped else "本轮翻译结束")
                + f" · 已译 {doc.counts['done']:,} 条 · 失败 {errors:,} 条",
                warning=bool(errors),
            )
            if deferred and not stopped and self.active == "editor":
                self.fragments()

        self.run("批量翻译", fn, finish, can_stop=True)

    def fragments(self, defer=False):
        from .fragments import fragment_plan

        self.flush()
        doc = self.ws.document

        def preview(result):
            candidates, waiting = result
            if defer and waiting:
                if self.confirm(
                    "优先翻译整段",
                    f"先翻译其他待译条目，暂缓 {len(waiting)} 条重复单行。"
                    "留在校对页时，结束后会自动预览可复用的译文。",
                    "开始翻译",
                ):
                    self.translate_pending(waiting)
            elif candidates:
                self.inspect.preview("复用整段中的单行", candidates)
            elif waiting:
                self.toast(f"{len(waiting)} 条单行所在的整段尚未译完，可先译整段再复用。")
            else:
                self.toast("未找到译文一致且通过校验的待复用单行。")

        self.run("检查整段中的单行", lambda _: fragment_plan(doc), preview)

    def speakers(self):
        from .quality import speaker_plan

        self.flush()
        doc = self.ws.document

        def preview(proposal):
            if proposal:
                self.inspect.preview("统一说话人译名", proposal)
            else:
                self.toast("未找到需统一的说话人。仅检查已锁定的句首姓名，跳过已确认的条目。")

        self.run("核对说话人", lambda _: speaker_plan(doc), preview)

    def retranslate(self, src):
        self.flush()
        doc = self.ws.document
        cfg = self.valid_connection().config(doc.options, doc.speakers)

        def show(value):
            self.inspect.preview("单句试译", {src: value}, trial=True)

        self.run("单句试译", lambda job: translate_one(doc, src, cfg, job.stop.is_set), show)

    def reuse(self, previous=False, *, manual=None):
        self.flush()
        doc = self.ws.document
        path = None
        if not previous and manual is None:
            path = self.pick("选择旧译", "旧缓存 (*.txt)" if doc.unity else "旧译或进度 (*.json)")
            if not path:
                return

        def read(job):
            if previous:
                data = doc.previous()
            elif manual is not None:
                saved = self.ws.folder.load(manual)
                data = saved["data"]
                # Prefer the matching project draft, without switching the active game or source.
                slot = self.ws.info["manual"][manual]
                draft = projects.read(self.ws.card["id"], slot, saved["manual_id"])
                for src, original, value, _ in draft["edits"]:
                    if src in data and data[src] == original:
                        data[src] = value
            elif doc.unity:
                data = cache.parse(cache.read_text(path))[0]
            else:
                data = load_json(path)["data"]
            return doc.proposal(data)

        def show(changes):
            if not changes:
                raise ValueError("没有可安全复用的译文，已保留当前修改。")
            self.inspect.preview("复用旧译", changes)

        self.run("核对历史译文", read, show)

    def show_history(self, source):
        doc = self.ws.document

        def read(job):
            cfg = {**doc.options, "terms": doc.glossary, "speakers": doc.speakers}
            pairs = history(doc, source, cfg).for_text(source)
            notes = select_notes(source, doc.options.get("story_notes", {}))
            return pairs, notes

        self.run("读取剧情上文", read, lambda data: self.inspect.history(*data))

    def replace_text(self):
        self.inspect.start_replace()

    def start_term(self, src, dst):
        self.go("terms")
        self.terms.new_term(src, dst)

    def change_options(self, values, callback, *, terms=False):
        self.flush()
        ws = self.ws

        # A fresh rows/counts mapping is built off-thread. Keep existing controls and focus intact.
        def validate(job):
            modified = copy(ws)
            if ws.document:
                modified.document = copy(ws.document)
                modified.document.dirty = set(ws.document.dirty)
            if terms:
                modified.set_terms(values)
            else:
                modified.set_options(values)
            modified.save()
            return modified

        def finish(result):
            ws.card, ws.policy_rev = result.card, result.policy_rev
            ws.policy, ws.policy_dirty = result.policy, result.policy_dirty
            ws.plan = None
            if ws.document:
                ws.document = self.editor.doc = result.document
                if not ws.card and terms:
                    ws.session_dirty = True
            callback(result)

        self.run("校验术语与译文" if terms else "保存翻译策略", validate, finish)

    def options_changed(self, text):
        if self.ws.game:
            self.unity.sync()
        if self.ws.document:
            self.editor.refilter()
        self.toast(text)
