"""MTool file I/O. Only the coordinator writes outputs or checkpoints."""

import codecs
import csv
import hashlib
import io
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def atomic_write(path: Path, data: bytes):
    temp = NamedTemporaryFile(dir=path.parent, delete=False)
    name = Path(temp.name)
    try:
        with temp:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(name, path)
    finally:
        name.unlink(missing_ok=True)


def unique_keys(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("JSON 包含重复键，已停止以避免丢失原文")
    return data


class Rows:
    def __init__(self, data):
        if not isinstance(data, dict) or any(
            not isinstance(k, str) or (v is not None and not isinstance(v, str))
            for k, v in data.items()
        ):
            raise ValueError("需要 MTool 原文到译文的 JSON 对象")
        self.data = data
        self.sources = list(data)
        self.targets = list(data.values())
        self.identical = set()

    def done(self, i):
        target = self.targets[i]
        return i in self.identical or bool(target and target.strip() and target != self.sources[i])

    def record(self, i, translation):
        self.targets[i] = translation
        if self.data is not None:
            self.data[self.sources[i]] = translation
        if translation == self.sources[i]:
            self.identical.add(i)

    def save(self):
        """In-memory updates are immediately visible to the caller."""


class TaskFile(Rows):
    def __init__(self, path):
        self.path = Path(path)
        self.snapshot = self.path.read_bytes()
        self.encoding = "utf-8-sig" if self.snapshot.startswith(codecs.BOM_UTF8) else "utf-8"
        text = self.snapshot.decode(self.encoding)
        self.csv_rows = None
        if self.path.suffix.lower() == ".json":
            data = json.loads(text, object_pairs_hook=unique_keys)
            super().__init__(data)
        elif self.path.suffix.lower() == ".csv":
            self.data = None
            self.identical = set()
            # Avoid numeric/NA type inference, including in columns we don't translate.
            self.csv_rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
            header = self.csv_rows[0] if self.csv_rows else []
            if header.count("Original Text") != 1 or header.count("Machine translation") != 1:
                raise ValueError("CSV 必须有且仅有一个 Original Text 和 Machine translation 列")
            self.rows = [row for row in self.csv_rows[1:] if row]
            if any(len(row) != len(header) for row in self.rows):
                raise ValueError("CSV 列数与表头不一致")
            self.target_col = header.index("Machine translation")
            source_col = header.index("Original Text")
            self.sources = [row[source_col] for row in self.rows]
            self.targets = [row[self.target_col] for row in self.rows]
        else:
            raise ValueError("仅支持 JSON 和 CSV 文件")

        # MTool exports source -> source. Only a successful identical translation
        # needs separate state. Bind it to this exact file, independent of workers.
        self.progress = self.path.with_name(self.path.name + ".mtool-progress.json")
        if self.progress.exists():
            try:
                state = json.loads(self.progress.read_text(encoding="utf-8"))
                if state["sha256"] == hashlib.sha256(self.snapshot).hexdigest():
                    self.identical = set(state["identical"])
            except (ValueError, KeyError, TypeError):
                print(f"{self.progress} 损坏，按译文内容恢复进度")

    def _serialize(self):
        if self.csv_rows is None:
            return json.dumps(self.data, ensure_ascii=False, indent=4).encode(self.encoding)
        for row, translation in zip(self.rows, self.targets):
            row[self.target_col] = translation
        output = io.StringIO(newline="")
        csv.writer(output, quoting=csv.QUOTE_ALL).writerows(self.csv_rows)
        return output.getvalue().encode(self.encoding)

    def save(self):
        data = self._serialize()
        if self.path.read_bytes() != self.snapshot:
            raise ValueError("文件在翻译期间被其他程序修改，已停止写入")
        if data != self.snapshot:
            backup = self.path.with_name(self.path.name + ".mtool.bak")
            if not backup.exists():
                atomic_write(backup, self.snapshot)
            atomic_write(self.path, data)
            self.snapshot = data
        # Never mark work complete before the corresponding translations are durable.
        if self.identical:
            state = {"sha256": hashlib.sha256(data).hexdigest(), "identical": sorted(self.identical)}
            atomic_write(self.progress, json.dumps(state).encode("utf-8"))
