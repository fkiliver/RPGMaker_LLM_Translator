"""手动翻译 MTool 导出的 ManualTransFile.json。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import repeat
import json

from tqdm import tqdm

from llm import create_backend, read_dictionary, translate, worker_count

global_dicts = ()


def main():
    with open("ManualTransFile.json", encoding="utf-8-sig") as fp:
        data = json.load(fp)
    terms = read_dictionary(global_dicts)
    with closing(create_backend("sakura")) as llm, ThreadPoolExecutor(worker_count()) as executor:
        iterator = executor.map(translate, repeat(llm), data.keys(), repeat(()), repeat(()), repeat(terms))
        results = dict(zip(data, tqdm(iterator, total=len(data))))

    with open("TranslatedFile.json", "w", encoding="utf-8") as fp:
        json.dump(results, fp, ensure_ascii=False, indent=4)


if __name__ == "__main__":
    main()
