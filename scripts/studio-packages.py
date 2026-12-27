"""Copy only the six known offline archives after checking their pinned digests."""

import os
from pathlib import Path
import sys


def main():
    sys.path.insert(0, os.environ["SAKURA_TRANSLATOR_ROOT"])
    from desktop.packages import LOADERS, TRANSLATORS

    source, target = map(Path, sys.argv[1:])
    target.mkdir(exist_ok=False, parents=True)
    entries = []
    for package in (*LOADERS.values(), *TRANSLATORS.values()):
        if not (source / package.name).is_file():
            raise FileNotFoundError(package.name)
        raw = package.read(source)
        with (target / package.name).open("xb") as stream:
            stream.write(raw)
        entries.append(f"{package.sha}  {package.name}")
    (target / "SHA256SUMS.txt").write_text("\n".join(entries) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
