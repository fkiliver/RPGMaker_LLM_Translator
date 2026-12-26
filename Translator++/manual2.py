"""翻译 ../TransFile/*.txt 中的空译文，写入 ../TranslatedFile/，保留原文件。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import repeat
from pathlib import Path
import re

from tqdm import tqdm

from llm import create_backend, read_dictionary, translate, worker_count

folder = Path("../TransFile")
output = Path("../TranslatedFile")
global_dicts = ()


def empty_rows(lines):
    for index, line in enumerate(lines):
        if line.lstrip("\ufeff \t").startswith(("#", "//", "r:", "sr:")):
            continue
        # 不将转义的等号当作分隔符。
        match = re.search(r"(?<!\\)=(?=[ \t\r\n]*\Z)", line)
        if match and not re.search(r"(?<!\\)=", line[:match.start()]):
            source = line[:match.start()].lstrip("\ufeff")
            if source.strip():
                yield index, source


def main():
    terms = read_dictionary(global_dicts)
    output.mkdir(exist_ok=True)
    with closing(create_backend("sakura")) as llm, ThreadPoolExecutor(worker_count()) as executor:
        for path in tqdm(sorted(folder.glob("*.txt"))):
            with path.open(encoding="utf-8", newline="") as fp:
                lines = fp.readlines()
            rows = dict(empty_rows(lines))
            iterator = executor.map(translate, repeat(llm), rows.values(), repeat(()), repeat(()), repeat(terms))
            for index, result in zip(rows, tqdm(iterator, total=len(rows))):
                raw = lines[index].rstrip("\r\n")
                lines[index] = raw.rstrip(" \t") + result + lines[index][len(raw):]
            with (output / path.name).open("w", encoding="utf-8", newline="") as fp:
                fp.writelines(lines)


if __name__ == "__main__":
    main()
