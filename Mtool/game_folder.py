"""Read selected MTool exports or structured MV/MZ text. Never execute or update a game."""

import hashlib
import io
import json
import re
import stat
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from .game_text import BREAK, RESOURCE, layout, needs_translation, signature, tokens

_MAP = re.compile(r"Map(\d{3,6})\.json$", re.IGNORECASE)
_MANUAL = re.compile(r"ManualTransFile(?:[._ -][^/\\]+)?\.json$", re.IGNORECASE)
_DATABASE = {
    "Actors.json": ("name", "nickname", "profile"),
    "Classes.json": ("name",),
    "Skills.json": ("name", "description", "message1", "message2"),
    "Items.json": ("name", "description"),
    "Weapons.json": ("name", "description"),
    "Armors.json": ("name", "description"),
    "Enemies.json": ("name",),
    "States.json": ("name", "message1", "message2", "message3", "message4"),
}
_MAX_FILE = 48 * 1024**2
_MAX_TOTAL = 512 * 1024**2


def plain(path):
    """Ignore symlinks and Windows reparse points, including junctions."""
    try:
        meta = path.lstat()
    except FileNotFoundError:
        return False
    return (stat.S_ISREG(meta.st_mode) or stat.S_ISDIR(meta.st_mode)) and not (
        getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("重复字段")
        result[key] = value
    return result


def _invalid_number(value):
    raise ValueError("无效数字")


def read_json(path):
    if not plain(path) or not path.is_file():
        raise ValueError("原始文件已移动或属于链接，请重新选择游戏。")
    if path.stat().st_size > _MAX_FILE:
        raise ValueError(f"{path.name} 超过 48 MiB，请分批导入。")
    with path.open("rb") as f:
        raw = f.read(_MAX_FILE + 1)
    if len(raw) > _MAX_FILE:
        raise ValueError("文件读取期间发生变化。")
    try:
        content = json.loads(
            raw.decode("utf-8-sig"), object_pairs_hook=_unique, parse_constant=_invalid_number
        )
    except (UnicodeError, ValueError, RecursionError):
        raise ValueError(f"{path.name} 不是可读的 UTF-8 JSON 或含重复字段，已停止导入。") from None
    return content, hashlib.sha256(raw).digest()


def _list(value):
    return value if isinstance(value, list) else []


def _objects(value):
    return (item for item in _list(value) if isinstance(item, dict))


def _events(commands):
    """Yield a mutable slot and a scene break, without interpreting plugin commands."""
    split = True
    speaker = None
    for command in _objects(commands):
        code = command.get("code")
        args = _list(command.get("parameters"))
        if code != 401:
            speaker = None
        if code in (111, 411, 412, 402, 403, 404, 201, 301, 601, 602, 603, 604, 115):
            split = True  # conditional branches, choice paths, transfers, battle results
        if code in (401, 405) and args:
            yield args, 0, split, speaker
            split = False
        elif code == 101 and len(args) > 4 and args[4]:
            if isinstance(args[4], str) and len(args[4]) <= 64 and not re.search(r"[\0\r\n]", args[4]):
                speaker = args[4].strip() or None
            yield args, 4, split, None  # MZ display name, never the face image filename
        elif code == 102 and args:
            for idx in range(len(_list(args[0]))):
                yield args[0], idx, True, None
            split = True
        elif code == 402 and len(args) > 1:
            yield args, 1, True, None  # match the name on the corresponding choice branch
        elif code in (320, 324, 325) and len(args) > 1:
            yield args, 1, True, None
            split = True


def slots(name, content):
    if name == "System.json" and isinstance(content, dict):
        # Only built-in labels. gameTitle, file names, switches, variables, scripts and
        # editor settings may be looked up by name, even if they look like dialogue.
        if content.get("currencyUnit"):
            yield content, "currencyUnit", True, None
        terms = content.get("terms")
        if isinstance(terms, dict):
            for field in ("basic", "commands", "params"):
                values = _list(terms.get(field))
                for index in range(len(values)):
                    yield values, index, True, None
            messages = terms.get("messages")
            if isinstance(messages, dict):
                for key in messages:
                    yield messages, key, True, None
    elif _MAP.fullmatch(name) and isinstance(content, dict):
        if content.get("displayName"):
            yield content, "displayName", True, None
        for event in _objects(content.get("events")):
            for page in _objects(event.get("pages")):
                yield from _events(page.get("list"))
    elif name == "CommonEvents.json":
        for event in _objects(content):
            yield from _events(event.get("list"))
    elif name == "Troops.json":
        for troop in _objects(content):
            for page in _objects(troop.get("pages")):
                yield from _events(page.get("list"))
    elif name in _DATABASE:
        for row in _objects(content):
            for key in _DATABASE[name]:
                if key in row:
                    yield row, key, True, None


def _file_order(path):
    match = _MAP.fullmatch(path.name)
    return (0, int(match[1])) if match else (1, path.name)


def _manual_files(root):
    # Only inspect the selected root, the usual www root and known export subfolders.
    for base in (root, root / "www"):
        if not plain(base) or not base.is_dir():
            continue
        for folder in (
            base,
            *(base / s for s in ("MTool", "TrsData", "translation", "translations", "ManualTransFile")),
        ):
            if not plain(folder) or not folder.is_dir():
                continue
            for path in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
                if (
                    _MANUAL.fullmatch(path.name)
                    and plain(path)
                    and path.is_file()
                    and not path.name.lower().endswith((".progress.json", ".review.json"))
                ):
                    yield path


class GameFolder:
    def __init__(self, path):
        self.root = Path(path)
        if not plain(self.root) or not self.root.is_dir():
            raise ValueError("请选择游戏根目录，不能使用目录链接。")
        root = self.root
        self.engine = "MTool"
        self.files = []
        self.manual = list(dict.fromkeys(_manual_files(root)))
        self.original = {}
        self.data_root = None
        for base in (root / "www", root):
            folder = base / "data"
            if not plain(base) or not plain(folder) or not folder.is_dir():
                continue
            if not plain(folder / "System.json") or not (folder / "System.json").is_file():
                continue
            self.engine = (
                "RPG Maker MZ"
                if (base / "js/rmmz_core.js").is_file()
                else "RPG Maker MV"
                if (base / "js/rpg_core.js").is_file() or base != root
                else "RPG Maker MV / MZ"
            )
            self.files = sorted(
                (
                    p
                    for p in folder.iterdir()
                    if (
                        p.name in _DATABASE
                        or p.name in ("CommonEvents.json", "Troops.json")
                        or _MAP.fullmatch(p.name)
                    )
                    and plain(p)
                    and p.is_file()
                ),
                key=_file_order,
            )
            self.data_root = folder
            break
        if not self.manual and not self.files:
            if list(root.glob("*_Data")):
                raise ValueError("这里像是 Unity 游戏，请改用 SakuraTranslator 的游戏接入页。")
            raise ValueError(
                "未找到 ManualTransFile.json 或可读的 MV/MZ 数据。请选择游戏根目录或 MTool 导出目录。"
            )
        if len(self.files) > 5000 or len(self.manual) > 128:
            raise ValueError("候选文件过多，请缩小选择范围。")

    def describe(self):
        return {
            "game": self.root.name,
            "engine": self.engine,
            "manual": [p.relative_to(self.root).as_posix() for p in self.manual],
            "files": len(self.files) + (1 if self.files else 0),
            "maps": sum(bool(_MAP.fullmatch(p.name)) for p in self.files),
        }

    def _read(self, path):
        if not all(plain(d) for d in reversed(path.parents) if d == self.root or self.root in d.parents):
            raise ValueError("目录结构已变化，请重新选择游戏。")
        return read_json(path)

    def load(self, index=None):
        if index is not None:
            if index < 0 or index >= len(self.manual):
                raise ValueError("译文文件不存在，请重新选择。")
            path = self.manual[index]
            data, digest = self._read(path)
            if (
                not isinstance(data, dict)
                or not data
                or not all(
                    isinstance(k, str) and (v is None or isinstance(v, str)) for k, v in data.items()
                )
            ):
                raise ValueError("请选择原文对应译文的 MTool JSON。")
            return {
                "name": path.name,
                "manual_id": digest.hex(),
                "data": data,
                "boundaries": [],
                "occurrences": len(data),
                "native": False,
            }
        if not self.files:
            raise ValueError("这里没有可提取的 MV/MZ 数据。")
        data, breaks, fingerprints, speakers = {}, [], {}, {}
        count = total = 0
        for path in [*self.files, self.data_root / "System.json"]:
            content, fingerprints[path] = self._read(path)
            total += path.stat().st_size
            if total > _MAX_TOTAL:
                raise ValueError("游戏数据超过 512 MiB，请使用 MTool 分批导出。")
            pending = True
            for obj, key, split, speaker in slots(path.name, content):
                pending |= split
                value = obj[key]
                if not isinstance(value, str) or not needs_translation(value):
                    continue
                count += 1
                # One JSON key may occur with several actors. An ambiguous speaker
                # must never bias a shared translation or a later context window.
                if value in data and speakers.get(value) != speaker:
                    speakers.pop(value, None)
                elif value not in data and speaker:
                    speakers[value] = speaker
                if value not in data:
                    if pending:
                        breaks.append(value)
                    data[value] = ""
                    pending = False
        if not data:
            raise ValueError("已识别引擎，但没有在标准事件和数据库中找到可翻译的日文。")
        if self.original and self.original != fingerprints:
            raise ValueError("提取后游戏文件已更新，请重新选择目录。")
        self.original = fingerprints
        identity = hashlib.sha256()
        for path, digest in fingerprints.items():
            identity.update(path.relative_to(self.root).as_posix().encode("utf-8") + b"\0" + digest)
        return {
            "name": self.root.name + ".json",
            "data": data,
            "boundaries": breaks,
            "speakers": speakers,
            "occurrences": count,
            "native": True,
            "source_id": identity.hexdigest(),
        }

    def overlay(self, data):
        """Return a read-only overlay archive. Keep non-display JSON fields intact."""
        if not self.original:
            raise ValueError("请先从游戏原始数据提取文本。")
        if GameFolder(self.root).files != self.files:
            raise ValueError("地图或数据库清单已变化，请重新提取并复用旧译。")
        output = io.BytesIO()
        changed = 0
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as zip_file:
            for path, fingerprint in self.original.items():
                content, actual = self._read(path)
                if fingerprint != actual:
                    raise ValueError(f"{path.name} 内容已变化，请重新提取并复用旧译。")
                edits = 0
                for obj, key, _, _speaker in slots(path.name, content):
                    source = obj[key]
                    if not isinstance(source, str) or not needs_translation(source):
                        continue
                    target = data.get(source)
                    if not target or not target.strip() or target == source:
                        continue
                    reference = signature(source)
                    if BREAK.findall(source) != BREAK.findall(target) or any(
                        a != b and (RESOURCE.search(a.strip()) or RESOURCE.search(b.strip()))
                        for a, b in zip(BREAK.split(source), BREAK.split(target))
                    ):
                        raise ValueError(f"{path.name} 译文的换行或资源路径发生了变化，请先检查。")
                    if (
                        "\0" in target
                        or re.search(r"</?think>", target, re.IGNORECASE)
                        or layout(source) != layout(target, reference)
                        or any(t.kind == "broken" for t in tokens(source))
                        or any(t.kind == "broken" for t in tokens(target, reference))
                    ):
                        raise ValueError(f"{path.name} 中有控制符或换行不匹配，请先检查译文。")
                    obj[key] = target
                    edits += 1
                if edits:
                    payload = json.dumps(
                        content, ensure_ascii=False, allow_nan=False, separators=(",", ":")
                    )
                    zip_file.writestr(path.relative_to(self.root).as_posix(), payload.encode("utf-8"))
                    changed += 1
        if not changed:
            raise ValueError("还没有可导出的改动。翻译或手工修改后再试。")
        return output.getvalue()
