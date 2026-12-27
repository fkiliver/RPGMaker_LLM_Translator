"""Secondary workspace actions shared by the native assistant and other pages."""

from PySide6.QtWidgets import QDialog

from .harness import planner, runner
from .harness.project import check_prompt, profile_id
from .harness.provider import Provider
from .harness.research import research
from .notes_dialog import NotesDialog
from .widgets import blocked


class AssistantTools:
    def guard_input(self, *values):
        # The input field belongs to this workspace, not to one connection.
        # Never send an accidentally pasted key to the other provider.
        translation = self.app.connection()
        analysis = self.analyst.connection(translation)
        for value in values:
            check_prompt(value, translation)
            check_prompt(value, analysis)

    def settings(self):
        if self.analyst.edit(self.app.connection()):
            self.auto_mode()
            self.mode_changed()
            self.app.toast("分析模型设置已更新，翻译模型保持原配置")

    def preview(self):
        from .preview_dialog import PreviewDialog

        request = self._request()
        request.validate()
        self.guard_input(request.instruction)
        dialog = PreviewDialog(self.app, self.snapshot, request)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def recheck(self, *, fresh=False):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QInputDialog, QLabel

        from .harness.adjudicate import check

        i = self.results.cursor
        snapshot = self.snapshot
        record = self.record
        if (
            i is None
            or self.results.readonly
            or not record
            or record["fingerprint"] != snapshot.fingerprint
        ):
            raise ValueError("建议已失效，请从当前工程重新分析。")
        item = self.results.items[i]
        rows = runner.Request.restore(record["config"]).rows(snapshot)
        if not fresh and item.audit and item == self.results.originals[i]:
            self.show_verdict(item, item.audit, rows)
            return
        conn = self._connection("model")
        if self.analyst.follow and "sakura" in conn.model.casefold():
            raise ValueError("复查需要支持指令的模型。请先配置独立的分析模型。")
        dialog = QInputDialog(self.app)
        dialog.setWindowTitle("复查候选")
        dialog.setOption(QInputDialog.UsePlainTextEditForTextInput, True)
        dialog.setLabelText(
            f"将向 {conn.model} 发送当前候选、相关术语和记忆，以及原选区中最多 12 条匹配文本。\n"
            f"接口  {conn.route}\n\n补充要求（可选）"
        )
        for field in dialog.findChildren(QLabel):
            field.setTextFormat(Qt.PlainText)
        dialog.setOkButtonText("发送并复查")
        dialog.setCancelButtonText("取消")
        dialog.resize(540, 280)
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            question = dialog.textValue().strip()
        finally:
            dialog.deleteLater()
        self.guard_input(question, item.target, item.source)
        structured, reasoning = self.analyst.structured, self.analyst.reasoning

        def run(job):
            provider = Provider(conn, cancelled=job.stop.is_set, structured=structured, reasoning=reasoning)
            return check(
                item,
                rows,
                snapshot.active_terms,
                snapshot.notes,
                provider,
                question=question,
                cancelled=job.stop.is_set,
            )

        self.app.run(
            "复查候选",
            run,
            lambda verdict: self.show_verdict(item, verdict, rows),
            assistant=True,
            can_stop=True,
        )

    def show_verdict(self, item, verdict, rows):
        from .verdict_dialog import VerdictDialog

        dialog = VerdictDialog(self.app, item, verdict, rows)
        try:
            if dialog.exec() == QDialog.Accepted and verdict.status == "revise":
                self.results.target.setPlainText(verdict.target)
                self.results.lock.setChecked(False)
                self.app.toast("已替换建议草稿，核对后再勾选写入")
            elif dialog.retry_requested:
                self.recheck(fresh=True)
        finally:
            dialog.deleteLater()

    def templates(self):
        from .recipe_dialog import RecipeDialog

        dialog = RecipeDialog(self.app, self.task.goal.toPlainText())
        try:
            if dialog.exec() == QDialog.Accepted:
                self.task.goal.setPlainText(dialog.instruction)
                try:
                    p = planner.plan(dialog.instruction, self.snapshot.facts)
                except ValueError:
                    self.task.plan_info.setText("已填入任务目标。请确认右侧工具或重新生成计划。")
                else:
                    self._planned(p)
        finally:
            dialog.deleteLater()

    def ask(self, question):
        try:
            self.app.flush()
            snap = self.snapshot
            rows = snap.select(**self._range())
            use_model = self.mode.currentData() == "model"
            conn = self._connection("model") if use_model else None
            self.guard_input(question)
            scope = (snap.fingerprint, tuple(line.id for line in rows), profile_id(conn) if conn else "")
            if scope != self.chat_scope:
                if conn and not self.app.confirm(
                    "仅在当前范围中检索",
                    f"将在 {len(rows):,} 行中检索，向 {conn.model} 发送问题、相关摘录和命中的资料。"
                    f"\n{conn.route}\n\n每问最多 4 次分析。追问可携带前两轮问答，切换范围会重置上下文。",
                    "开始问答",
                ):
                    self.chat.busy(False)
                    return
                self.chat.reset()
                self.chat.question.setText(question)
                self.chat_scope = scope
            self.chat.busy(True)
            past = self.chat.history()
            structured, reasoning = self.analyst.structured, self.analyst.reasoning

            def run(job):
                ask = (
                    Provider(conn, cancelled=job.stop.is_set, structured=structured, reasoning=reasoning)
                    if conn
                    else None
                )
                return research(
                    question,
                    rows,
                    snap.active_terms,
                    snap.notes,
                    ask,
                    cancelled=job.stop.is_set,
                    progress=job.events.notice.emit,
                    history=past,
                )

            self.app.run(
                "工程问答",
                run,
                lambda answer: self.chat.reply(question, answer, rows),
                assistant=True,
                can_stop=True,
                on_error=self.chat.failed,
            )
        except (ValueError, OSError) as exc:
            self.chat.failed(str(exc))
            raise

    def notes(self):
        ws = self.app.ws
        if not ws:
            return
        dialog = NotesDialog(self.app, ws.notes, ws.unity)
        try:
            if dialog.exec() != QDialog.Accepted or dialog.notes == ws.notes:
                return
            notes = dict(dialog.notes)
        finally:
            dialog.deleteLater()
        if not self.can_leave():
            return
        values = (
            {**ws.policy, "StoryNotes": notes}
            if ws.unity
            else {**ws.document.options, "story_notes": notes}
        )

        def changed(_result):
            self.undo = None
            self.app.options_changed("剧情记忆已更新" + (" · 请在游戏接入页预览新配置" if ws.game else ""))
            self.sync()

        self.app.change_options(values, changed)

    def jump(self, number):
        src = self.snapshot.line(number).source
        editor = self.app.editor
        if src not in editor.model.items:
            with blocked(editor.filter), blocked(editor.search):
                editor.search.clear()
                editor.filter.setCurrentIndex(0)
        editor.refilter(src)
        self.app.go("editor")
        editor.table.scrollTo(editor.table.currentIndex())
