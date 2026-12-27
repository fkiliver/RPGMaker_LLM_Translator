"""Keep non-sensitive sizing preferences across launches, including DPI changes."""

import json

from Mtool import projects
from Mtool.game_folder import plain
from Mtool.task_file import atomic_write


def location():
    return projects.location().with_name("studio-layout.json")


def load():
    path = location()
    try:
        if not path.is_file() or not plain(path.parent) or not plain(path):
            return {}
        with path.open("rb") as stream:
            value = json.loads(stream.read(2049))
        fields = ("width", "height", "inspector")
        if (
            not isinstance(value, dict)
            or type(value.get("maximized")) is not bool
            or any(type(value.get(k)) is not int or not 1 <= value[k] <= 32000 for k in fields)
        ):
            return {}
        return value
    except (OSError, ValueError, RecursionError):
        return {}


def save(window):
    path = location()
    rect = window.normalGeometry()
    width, height = (rect.width(), rect.height()) if rect.isValid() else (1330, 820)
    value = dict(
        maximized=window.isMaximized(), width=width, height=height, inspector=window.editor.preferred_width
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if (
            plain(path.parent)
            and not path.is_symlink()
            and (not path.exists() or path.is_file() and plain(path))
        ):
            atomic_write(path, json.dumps(value, sort_keys=True).encode("ascii"))
    except OSError:
        # A missing layout file is harmless. Never block closing or saving an actual project.
        pass


def show(app, window):
    available = app.primaryScreen().availableGeometry()
    settings = load()
    if settings:
        w = min(settings["width"], available.width() - 24)
        h = min(settings["height"], available.height() - 64)
        window.resize(w, h)
        window.editor.set_inspector_width(min(settings["inspector"], max(320, w - 620)))
    if settings.get("maximized", available.width() < 1380 or available.height() < 860):
        window.showMaximized()
    else:
        window.show()
    app.aboutToQuit.connect(lambda: save(window))
