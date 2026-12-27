"""Width-aware merge plan for the two engines' shared glossary format."""

from collections import defaultdict
from dataclasses import dataclass

from Mtool.glossary import Glossary, units


def _groups(terms):
    groups = defaultdict(list)
    for item in Glossary.from_dict(terms).entries:
        groups["".join(part for _, _, part in units(item.src))].append(item)
    return groups


def describe(term):
    mode = "锁定" if term.lock else "提示"
    return f"{term.dst}  ·  {mode}" + ("  ·  " + term.info if term.info else "")


@dataclass
class Merge:
    rows: list
    kinds: dict
    changes: dict

    @property
    def added(self):
        return {s for s, kind in self.kinds.items() if kind == "新增"}

    def apply(self, current, selected):
        result = current.copy()
        for key, (destination, value) in self.changes.items():
            if key in selected:
                result[destination] = value
        return result


def prepare(current, incoming):
    existing, additions = _groups(current), _groups(incoming)
    if not additions:
        raise ValueError("导入的术语表为空。")
    result = Merge([], {}, {})
    for normalized, group in additions.items():
        prior = existing.get(normalized, [])
        for item in group:
            source = item.src
            current_text = ""
            if len(group) != 1 or len(prior) > 1:
                status = "歧义"
                current_text = "全半角对应多个词条，已跳过"
            elif prior:
                old = prior[0]
                current_text = describe(old)
                if source != old.src:
                    current_text = f"{old.src} → {current_text}"
                status = (
                    "一致" if (item.dst, item.info, item.lock) == (old.dst, old.info, old.lock) else "冲突"
                )
            else:
                status = "新增"
            result.kinds[source] = status
            result.rows.append((source, current_text, describe(item)))
            if status in ("新增", "冲突"):
                result.changes[source] = (prior[0].src if prior else source, incoming[source])
    return result
