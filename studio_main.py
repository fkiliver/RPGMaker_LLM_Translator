"""Direct native entry point. Never launch a web server, browser, or a selected game."""

import os
from pathlib import Path
import sys


def locate_core():
    if not getattr(sys, "frozen", False):
        root = Path(__file__).resolve().parent
        sibling = Path(os.environ.get("SAKURA_TRANSLATOR_ROOT") or root.parent / "SakuraTranslator")
        if not (sibling / "desktop/policy.py").is_file():
            raise RuntimeError("请将配套 SakuraTranslator 源码放在相邻目录，或设置 SAKURA_TRANSLATOR_ROOT。")
        sys.path.insert(0, str(sibling.resolve()))
        sys.path.insert(0, str(root / "Translator++"))


def main():
    verify = sys.argv[1:] in (["--verify"], ["--verify-bridge"])
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication([sys.argv[0]])
    try:
        locate_core()
        from studio.placement import show
        from studio.widgets import style
        from studio.window import Studio

        style(app)
        if verify:
            from studio.verification import verify_bundle

            return verify_bundle(app, plus=sys.argv[1] == "--verify-bridge")
        window = Studio()
    except Exception as exc:
        if verify:
            if sys.stderr:
                import traceback

                traceback.print_exc()
            return 1
        QMessageBox.critical(
            None,
            "游戏翻译助手",
            str(exc) if isinstance(exc, RuntimeError) else "桌面组件未能加载，请检查安装包完整性。",
        )
        return 1

    def report(exc_type, value, tb):
        if sys.stderr:
            sys.__excepthook__(exc_type, value, tb)
        window.report(f"操作未完成（{exc_type.__name__}），请检查任务记录。")

    sys.excepthook = report
    show(app, window)
    if len(sys.argv) == 2:
        selected = Path(sys.argv[1]).absolute()
        QTimer.singleShot(0, lambda: window.guard(lambda: window.open_path(selected)))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
