"""桌面版的位置、原始執行檔及各平台專用的啟動入口。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


def install_dir():
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/prompt-model-router/orca"
    if sys.platform == "win32":
        return local_app_data() / "prompt-model-router/orca"
    return Path.home() / ".local/share/prompt-model-router/orca"


def local_app_data():
    return Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local")


def profile():
    if configured := os.getenv("ORCA_USER_DATA_PATH"):
        return Path(configured).expanduser().resolve()
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/orca"
    if sys.platform == "win32":
        return Path(os.getenv("APPDATA") or Path.home() / "AppData/Roaming") / "orca"
    return Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "orca"


def find_client():
    if sys.platform == "darwin":
        roots = [
            Path("/Applications/Orca.app/Contents/Resources"),
            Path.home() / "Applications/Orca.app/Contents/Resources",
        ]
    elif sys.platform == "win32":
        roots = [
            local_app_data() / "Programs/Orca/resources",
            Path(os.getenv("ProgramFiles") or "C:/Program Files") / "Orca/resources",
            local_app_data() / "Orca/resources",
        ]
    else:
        roots = [Path("/opt/Orca/resources"), Path("/usr/lib/orca/resources")]
    for root in roots:
        candidate = root / "app.asar.unpacked/out/cli/runtime/client.js"
        if candidate.is_file():
            return candidate
    raise ValueError(
        "找不到 Orca 安裝目錄，請用 --client 指定 Orca 的 runtime/client.js"
    )


def launcher(root, name):
    return root / "bin" / (name + ".exe" if sys.platform == "win32" else name)


def command_value(exe):
    if sys.platform == "win32":
        return subprocess.list2cmdline([str(exe)])
    return shlex.quote(str(exe))


def windows_command(exe, name):
    """支援原生 exe 及 npm 標準套件。不以 cmd.exe 重新解讀使用者參數。"""
    if exe.suffix.lower() == ".exe":
        return [str(exe)]
    packages = {"codex": "@openai/codex", "claude": "@anthropic-ai/claude-code"}
    if (
        name in packages
        and exe.stem.casefold() == name
        and exe.suffix.lower() in ("", ".cmd", ".ps1")
    ):
        package = exe.parent / "node_modules" / packages[name]
        manifest = package / "package.json"
        if manifest.is_file():
            info = json.loads(manifest.read_text(encoding="utf-8"))
            entry = info.get("bin")
            if isinstance(entry, dict):
                entry = entry.get(name)
            if info.get("name") == packages[name] and isinstance(entry, str):
                target = (package / entry).resolve(strict=True)
                if target.is_file() and target.is_relative_to(package.resolve()):
                    if target.suffix.lower() == ".exe":
                        return [str(target)]
                    if target.suffix.lower() in (".js", ".cjs", ".mjs"):
                        node = shutil.which("node.exe")
                        if node:
                            return [node, str(target)]
    raise ValueError("找不到可直接啟動的 Windows 程式，請用 --executable 指定原廠 .exe")


def native_command(executable, name):
    if executable:
        exe = Path(executable).expanduser()
        if not exe.is_absolute() or not exe.is_file() or not os.access(exe, os.X_OK):
            raise ValueError("請指定可執行檔的絕對路徑")
    else:
        found = shutil.which(name)
        if not found or not Path(found).is_absolute():
            raise ValueError("找不到代理，請用 --executable 指定原廠執行檔")
        exe = Path(found)
    return windows_command(exe, name) if sys.platform == "win32" else [str(exe)]


def write_launcher(path, argv):
    """啟動器在安裝時建立，保留參數界線及標準管線。"""
    if sys.platform != "win32":
        path.write_text(
            "#!/bin/sh\nexec " + shlex.join(argv) + ' "$@"\n', encoding="utf-8"
        )
        path.chmod(0o700)
        return
    base = Path(os.environ["SystemRoot"]) / "Microsoft.NET"
    compiler = next(
        (
            p
            for variant in ("Framework64", "Framework")
            if (p := base / variant / "v4.0.30319/csc.exe").is_file()
        ),
        None,
    )
    if not compiler:
        raise ValueError("找不到 Windows .NET Framework 4 的 csc.exe")
    template = Path(__file__).with_name("launcher.cs").read_text(encoding="utf-8")
    values = ", ".join('@"' + a.replace('"', '""') + '"' for a in argv)
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "launcher.cs"
        source.write_text(template.replace("/*ARGS*/", values), encoding="utf-8-sig")
        subprocess.run(
            [str(compiler), "/nologo", "/target:exe", "/out:" + str(path), str(source)],
            check=True,
            timeout=45,
        )
