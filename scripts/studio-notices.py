"""Assemble local third-party notices without copying an environment or user data."""

from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
import platform
import shutil
import sys

# Only modules used by the desktop bundle or its packaging runtime.
PACKAGES = """
annotated-doc annotated-types anyio certifi charset-normalizer click colorama fastapi h11
httpcore httpx idna opentelemetry-api packaging pydantic pydantic_core pyinstaller requests
setuptools starlette tqdm typing-inspection typing_extensions tzdata urllib3 uvicorn
""".split()


def main(destination):
    destination.mkdir(parents=True, exist_ok=False)
    qt = Path(__file__).resolve().parents[1] / "studio/licenses"
    for name in ("LGPL-3.0-only.txt", "GPL-3.0-only.txt", "Bepis-MIT.txt", "BepInEx6-LGPL-2.1.txt"):
        shutil.copyfile(qt / name, destination / name)
    pyside = distribution("PySide6_Essentials")
    shiboken = distribution("shiboken6")
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", destination / "Python.txt")
    notes = [
        "Sakura Studio · Desktop distribution",
        "",
        f"Python {platform.python_version()} (Python.txt)",
        f"PySide6 Essentials / Qt {pyside.version}, shiboken6 {shiboken.version}",
        "Qt and Qt for Python are used as dynamically loaded libraries under LGPL v3.",
        "See LGPL-3.0-only.txt and GPL-3.0-only.txt. Upstream sources and versions:",
        "https://code.qt.io/cgit/qt/qtbase.git/",
        "https://code.qt.io/cgit/qt/qtsvg.git/",
        "https://code.qt.io/cgit/pyside/pyside-setup.git/",
        "See docs/studio.md for instructions to run from source with compatible libraries.",
        "",
        "Optional Unity archives are distributed unchanged. Upstream sources and notices:",
        "BepInEx 5.4.23.6 and XUnity.AutoTranslator 5.6.4 (Bepis-MIT.txt)",
        "https://github.com/BepInEx/BepInEx/tree/v5.4.23.6",
        "https://github.com/bbepis/XUnity.AutoTranslator/tree/v5.6.4",
        "BepInEx 6 Unity IL2CPP BE 794 (BepInEx6-LGPL-2.1.txt)",
        "https://github.com/BepInEx/BepInEx/tree/54792c7",
        "",
        "Python libraries and packaging runtime (versions from the build environment):",
    ]
    for name in PACKAGES:
        try:
            dist = distribution(name)
        except PackageNotFoundError:
            continue
        licenses = [
            f
            for f in dist.files or ()
            if f.parts[0].endswith(".dist-info")
            and ".." not in f.parts
            and f.name.lower().startswith(("licen", "copying", "notice"))
        ]
        if not licenses:
            raise RuntimeError(f"Check notices for {name}")
        notes.append(f"{name} {dist.version}")
        for index, path in enumerate(licenses, 1):
            target = destination / f"{name}-{index}-{path.name}"
            shutil.copyfile(dist.locate_file(path), target)
    (destination / "NOTICE.txt").write_text("\n".join(notes) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
