"""以標準函式庫建立 wheel、原始碼封存與獨立 zipapp。"""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parent
VERSION = "2.1.0rc1"
DIST_INFO = "prompt_model_router-" + VERSION + ".dist-info"


def get_requires_for_build_wheel(config_settings=None):
    return []


def get_requires_for_build_sdist(config_settings=None):
    return []


def _metadata():
    return ("Metadata-Version: 2.1\nName: prompt-model-router\nVersion: " + VERSION +
            "\nSummary: Offline prompt difficulty routing\nRequires-Python: >=3.10\n"
            "License: MIT\nDescription-Content-Type: text/markdown\n\n" +
            (ROOT / "README.md").read_text(encoding="utf-8"))


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    destination = Path(metadata_directory) / DIST_INFO
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "METADATA").write_text(_metadata(), encoding="utf-8")
    (destination / "WHEEL").write_text("Wheel-Version: 1.0\nGenerator: pmr-stdlib\nRoot-Is-Purelib: true\nTag: py3-none-any\n", encoding="utf-8")
    return DIST_INFO


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    destination = Path(wheel_directory)
    destination.mkdir(parents=True, exist_ok=True)
    filename = "prompt_model_router-" + VERSION + "-py3-none-any.whl"
    files = {}
    for path in sorted((ROOT / "src" / "prompt_model_router").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            files[path.relative_to(ROOT / "src").as_posix()] = path.read_bytes()
    files[DIST_INFO + "/METADATA"] = _metadata().encode("utf-8")
    files[DIST_INFO + "/WHEEL"] = b"Wheel-Version: 1.0\nGenerator: pmr-stdlib\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    files[DIST_INFO + "/entry_points.txt"] = b"[console_scripts]\npmr = prompt_model_router.cli:main\n"
    files[DIST_INFO + "/LICENSE"] = (ROOT / "LICENSE").read_bytes()
    records = []
    with zipfile.ZipFile(destination / filename, "w", zipfile.ZIP_DEFLATED) as wheel:
        for name, data in files.items():
            wheel.writestr(name, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
            records.append(name + ",sha256=" + digest + "," + str(len(data)))
        records.append(DIST_INFO + "/RECORD,,")
        wheel.writestr(DIST_INFO + "/RECORD", "\n".join(records) + "\n")
    return filename


def build_sdist(sdist_directory, config_settings=None):
    destination = Path(sdist_directory)
    destination.mkdir(parents=True, exist_ok=True)
    filename = "prompt_model_router-" + VERSION + ".tar.gz"
    with tarfile.open(destination / filename, "w:gz") as archive:
        for name in ("src", "schema", "docs", "scripts", "tests", "tools", "pyproject.toml", "build_backend.py", "README.md", "README.zh-TW.md", "CHANGELOG.md", "LICENSE", "SKILL.md", "references"):
            archive.add(ROOT / name, arcname="prompt_model_router-" + VERSION + "/" + name,
                        filter=lambda item: None if "__pycache__" in item.name or item.name.endswith(".pyc") else item)
    return filename


def build_zipapp(directory):
    destination = Path(directory)
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination / "pmr.pyz", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("__main__.py", "from prompt_model_router.cli import main\nraise SystemExit(main())\n")
        for path in sorted((ROOT / "src" / "prompt_model_router").rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                archive.write(path, path.relative_to(ROOT / "src").as_posix())
    return "pmr.pyz"


if __name__ == "__main__":
    print(build_wheel(ROOT / "dist"))
    print(build_sdist(ROOT / "dist"))
    print(build_zipapp(ROOT / "dist"))
