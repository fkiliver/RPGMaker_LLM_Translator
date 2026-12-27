"""Open a project directly against the two cores. No listener, browser or helper process."""

from pathlib import Path

from Mtool import projects
from Mtool.game_folder import GameFolder
from Mtool.glossary import Glossary
from Mtool.library import scan
from desktop import policy, receipts, translation_cache as cache
from desktop.game import detect
from desktop.install import Install
from desktop.packages import resources
from desktop.settings import merge

from .documents import BASE, Document, load_json


def scan_folder(root):
    found = scan(root, "both")
    cards = projects.remember(found)
    single = cards[0] if len(cards) == 1 and found.paths[0] == found.root else None
    note = f"已识别 {len(cards)} 个工程"
    if not cards:
        note = "未找到可识别的游戏，请检查目录或直接打开 MTool 文件"
    if found.skipped:
        note += f" · 跳过 {found.skipped} 个目录"
    if found.limited:
        note += " · 扫描到达上限，请缩小范围"
    return cards, single, note


class Workspace:
    def __init__(self, name, *, card=None, root=None, document=None):
        self.name, self.card, self.root = name, card, root
        self.document = document
        self.unity = bool(card and card["family"] == "unity" or document and document.unity)
        self.family = "unity" if self.unity else "rpg"
        self.engine = ("Unity" if self.unity else "MTool") if not card else card["engine"]
        self.folder = self.game = self.undo = self.plan = None
        self.slot = self.warning = self.cache_note = ""
        self.policy = policy.defaults() if self.unity else None
        if self.unity and document:
            self.policy["Dict"] = document.options["terms"]
            self.policy["StoryNotes"] = document.options.get("story_notes", {})
        self.policy_rev = 0
        self.policy_dirty = False
        self.legacy = {}
        self.bundle = None
        self.installed = False
        self.info = {}
        self.session_dirty = False

    @classmethod
    def open(cls, card, slot=None, bundle=None):
        root = projects.resolve(card["id"], card["family"])
        obj = cls(root.name, card=card, root=root)
        if obj.unity:
            obj.open_unity(bundle)
        else:
            obj.open_rpg(slot)
        return obj

    @classmethod
    def file(cls, path):
        path = Path(path).absolute()
        if path.suffix.lower() == ".txt":
            rows, skipped = cache.parse(cache.read_text(path))
            doc = Document({"data": rows, "skipped": skipped}, unity=True, origin=path)
        elif path.suffix.lower() == ".json":
            source = load_json(path)
            doc = Document(source, unity=source.get("unity", False), origin=path)
        else:
            raise ValueError("请选择 MTool JSON、工作台进度或 Unity 翻译缓存 TXT。")
        return cls(path.name, document=doc)

    @property
    def sources(self):
        if not self.folder:
            return {}
        choices = {"native": f"原生数据 · {self.info['maps']} 张地图"} if self.folder.files else {}
        return {**choices, **{name: name for name in self.info["manual"]}}

    @property
    def terms(self):
        return self.policy["Dict"] if self.unity else self.document.options["terms"]

    @property
    def notes(self):
        if self.unity:
            return self.policy["StoryNotes"]
        return self.document.options.get("story_notes", {})

    def set_notes(self, notes):
        if self.unity:
            self.set_options({**self.policy, "StoryNotes": notes})
        else:
            self.set_options({**self.document.options, "story_notes": notes})

    @property
    def active_terms(self):
        return {} if self.unity and self.policy["DictMode"] == "None" else self.terms

    def open_rpg(self, slot):
        self.folder = folder = GameFolder(self.root)
        self.info = folder.describe()
        self.card = projects.register(self.root, "rpg", folder.engine)
        self.engine = folder.engine
        if slot is None:
            active = self.card.get("slot")
            slot = active if active in self.sources else next(iter(self.sources))
        if slot not in self.sources:
            raise ValueError("已选来源发生变化，请重新打开工程。")
        self.slot = slot
        index = None if slot == "native" else self.info["manual"].index(slot)
        try:
            doc = folder.load(index)
        except ValueError as exc:
            if slot != "native" or not self.info["manual"]:
                raise
            # A game may have an empty database but a working MTool export.
            self.warning = str(exc) + " 已读取 MTool 导出。"
            self.slot, index = self.info["manual"][0], 0
            doc = folder.load(index)
        stamp = doc.get("source_id") or doc["manual_id"]
        self.info["occurrences"] = doc["occurrences"]
        self.document = Document(
            doc,
            key=(self.card["id"], self.slot, stamp),
            origin=folder.manual[index] if index is not None else None,
        )
        if not self.document.rev or self.card.get("slot") != self.slot:
            self.card = self.document.commit(force=True)

    def open_unity(self, bundle=None):
        self.bundle = bundle or resources()
        self.game = game = detect(self.root)
        self.info = game.describe(self.bundle[1])
        self.engine, self.installed = game.runtime, self.info["installed"]
        self.card = projects.register(self.root, "unity", game.runtime, self.installed)
        self.undo = receipts.recover(game)
        self.legacy = policy.read_sakura(game.ini())
        saved = projects.strategy(self.card["id"])
        self.policy_rev = saved["rev"]
        if saved["options"] is not None:
            self.policy = policy.checked(saved["options"])
            if "StoryNotes" not in saved["options"] and "storynotes" in self.legacy:
                self.policy = policy.from_ini({"storynotes": self.legacy["storynotes"]}, current=self.policy)
        else:
            self.policy = policy.from_ini(self.legacy)
        Glossary.from_dict(self.policy["Dict"])
        try:
            self.document = self.load_cache()
        except (OSError, ValueError) as exc:
            self.cache_note = str(exc) if isinstance(exc, ValueError) else "读取缓存失败，请检查访问权限。"

    def load_cache(self, path=None):
        default = cache.game_file(self.game, "cache")
        path = Path(path).absolute() if path else default
        if not path.is_file():
            raise ValueError("尚未生成自动翻译缓存。接入后运行游戏，出现对白再刷新。")
        rows, skipped = cache.parse(cache.read_text(path))
        key = (self.card["id"], "cache", "unity") if path == default else None
        doc = Document(
            dict(data=rows, skipped=skipped),
            unity=True,
            origin=path,
            key=key,
            options={**BASE, "terms": self.active_terms, "story_notes": self.notes},
        )
        if key and (not doc.rev or self.card.get("total") != len(doc.keys) or doc.old_cache_keys):
            self.card = doc.commit(force=True)
        return doc

    def save(self, *, exported=False, check_policy=False):
        if self.unity and self.policy_dirty and self.card:
            options = policy.checked(self.policy)
            Glossary.from_dict(options["Dict"])
            if self.document and self.document.key:
                self.card = self.document.commit(
                    force=True, exported=exported, strategy_options=options, strategy_rev=self.policy_rev
                )
                self.policy_rev += 1
                self.policy_dirty = False
                return
            result = projects.strategy(self.card["id"], rev=self.policy_rev, options=options)
            self.card, self.policy_rev = result["project"], result["rev"]
            self.policy_dirty = False
        if self.document:
            expected = self.policy_rev if check_policy and self.unity else None
            card = self.document.commit(exported=exported, expected_strategy_rev=expected)
            if card:
                self.card = card

    def set_options(self, options):
        if self.unity:
            updated = policy.checked(options)
            Glossary.from_dict(updated["Dict"])
            if self.document:
                terms = updated["Dict"] if updated["DictMode"] != "None" else {}
                options = {**self.document.options, "terms": terms, "story_notes": updated["StoryNotes"]}
                if options != self.document.options:
                    self.document.apply_options(options)
            self.policy = updated
            self.policy_dirty = True
            self.plan = None
        else:
            self.document.apply_options(options)

    def set_terms(self, terms):
        if not self.unity:
            self.set_options({**self.document.options, "terms": terms})
            return
        mode = self.policy["DictMode"]
        if terms and mode == "None":
            mode = "MatchOriginalText"
        self.set_options({**self.policy, "Dict": terms, "DictMode": mode})

    def settings(self, connection):
        if not self.game:
            raise ValueError("请先打开 Unity 工程。")
        return {**connection.plugin(), **policy.plugin_options(self.policy)}

    def ini(self, connection):
        return merge(self.game.ini(), self.settings(connection), self.policy["ComponentMode"])

    def preview(self, connection):
        self.plan = None
        settings = self.settings(connection)
        action = Install(self.game, *self.bundle)
        if policy.read_sakura(action.config) != self.legacy:
            raise ValueError("游戏配置已改变，请重新打开工程后再预览。")
        changes = action.prepare(settings, self.policy["ComponentMode"])
        self.plan = (action, settings) if changes else None
        return changes

    def install(self, connection):
        if not self.plan or self.plan[1] != self.settings(connection):
            raise ValueError("模型或策略已改变，请重新预览。")
        action = self.plan[0]
        self.plan = None
        backup = action.apply()
        self.undo = action
        saved = receipts.save(action)
        self.refresh_game()
        return backup, saved

    def rollback(self):
        if not self.undo:
            raise ValueError("此工程没有可还原的安装。")
        self.plan = None
        self.undo.undo()
        receipts.forget(self.undo.game, self.undo.backup)
        self.undo = None
        self.refresh_game()

    def refresh_game(self):
        self.game = detect(self.root)
        self.info = self.game.describe(self.bundle[1])
        self.legacy = policy.read_sakura(self.game.ini())
        self.installed = self.info["installed"]
        try:
            self.card = projects.connected(self.card["id"], self.installed)
        except ValueError as exc:
            self.warning = "游戏文件已处理，工程状态更新失败 · " + str(exc)
