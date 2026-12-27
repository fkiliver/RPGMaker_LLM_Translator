"""Private pipe to the optional Windows launcher. No network listener or game writes."""

import base64
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from . import projects
from .library import scan


def dispatch(request):
    action = request.get("action")
    if action == "list":
        return {"games": projects.catalog()}
    if action == "backup":
        projects.backup(Path(request["file"]))
        return {"saved": True}
    if action == "scan":
        root = Path(request["root"])
        if not root.is_absolute():
            raise ValueError("请选择游戏库所在的目录。")
        found = scan(root, "both")
        cards = projects.remember(found)
        return {
            "games": cards,
            "single": len(cards) == 1 and found.paths[0] == found.root,
            "skipped": found.skipped,
            "limited": found.limited,
        }
    if action == "edit":
        return {"project": projects.edit(projects.ProjectEdit.model_validate(request["edit"]))}
    if action == "open" and request.get("family") in projects._FAMILIES:
        return {"root": str(projects.resolve(request["id"], request["family"]))}
    raise ValueError("不支持的工程操作。")


def serve():
    for raw in sys.stdin.buffer:
        try:
            request = json.loads(base64.b64decode(raw.strip(), validate=True))
            result = dispatch(request)
        except (ValidationError, KeyError, TypeError, AttributeError, RecursionError, UnicodeError):
            result = {"error": "无法解析工程请求。"}
        except ValueError as err:
            result = {"error": str(err)}
        except OSError:
            result = {"error": "无法访问所选目录。请检查目录位置与权限。"}
        print(json.dumps(result, ensure_ascii=True, separators=(",", ":")), flush=True)
