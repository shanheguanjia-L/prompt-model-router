"""用原始碼安裝可移除的 Orca 代理入口，不修改原廠程式。"""

from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile

if __package__:
    from . import platforms
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import platforms

HERE = Path(__file__).resolve().parent
AGENTS = {"codex": "codex", "claude": "claude", "antigravity": "agy"}
BASE = platforms.install_dir()


def bundle(dest):
    """只打包路由套件與橋接程式，排除工作區、測試、快取及本機設定。"""
    src = HERE.parents[1] / "src"
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "__main__.py", "from orca.bridge import start\nraise SystemExit(start())\n"
        )
        for name in (
            "__init__.py",
            "bridge.py",
            "chat.py",
            "labels.py",
            "codex.py",
            "scope.py",
        ):
            archive.write(HERE / name, "orca/" + name)
        for file in sorted((src / "prompt_model_router").rglob("*")):
            if file.is_file() and file.suffix in {".py", ".json"}:
                archive.write(file, file.relative_to(src).as_posix())
        archive.write(src.parent / "LICENSE", "LICENSE")


def agy_path():
    # 這版 Orca 只透過 API 回傳變數名稱。唯讀核對該代理的 PATH，避免誤刪手動設定。
    home = platforms.profile()
    db = home / "profiles/local-default/profile-state.db"
    con = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        return con.execute(
            "SELECT (SELECT json_extract(payload,'$.agentDefaultEnv.antigravity.PATH') FROM profile_state_documents WHERE domain='settings')"
        ).fetchone()[0]
    finally:
        con.close()


def sync(args, config, action):
    client = args.client or platforms.find_client()
    if not client.is_file():
        raise ValueError("找不到 Orca 執行環境，請指定 --client")
    value = config["value"]
    via_path = args.agent == "antigravity"
    expected = agy_path() if via_path else None
    if via_path and expected is not None and expected != value:
        raise ValueError("Antigravity 已有其他 PATH，未覆寫")
    proc = subprocess.run(
        [
            "node",
            str(HERE / "runtime.cjs"),
            str(client.resolve()),
            args.agent,
            action,
        ],
        input=json.dumps(dict(expected=expected, value=value)),
        env={**os.environ, "ORCA_USER_DATA_PATH": str(platforms.profile())},
        encoding="utf-8",
        capture_output=True,
        text=True,
        timeout=35,
    )
    if proc.returncode:
        raise ValueError(
            proc.stderr.strip().splitlines()[0]
            if proc.stderr.strip()
            else "Orca 回應失敗"
        )
    state = proc.stdout.strip()
    if state not in ("connected", "disconnected"):
        raise ValueError("無法核對 Orca 的回應")
    if via_path and action != "status":
        wanted = value if action == "install" else None
        for _ in range(40):
            if agy_path() == wanted:
                break
            time.sleep(0.1)
        else:
            raise ValueError("Orca 尚未確認代理的 PATH，請核對設定")
    return state


def plan(args, root):
    if not args.workspace:
        raise ValueError("至少指定一個 --workspace")
    folders = [p.expanduser().resolve(strict=True) for p in args.workspace]
    if any(not p.is_dir() or p == p.parent for p in folders):
        raise ValueError("請指定專案目錄，不能指定整個檔案系統")
    name = AGENTS[args.agent]
    launcher = platforms.launcher(root, name)
    command = platforms.native_command(args.executable, name)
    if Path(command[0]).resolve().is_relative_to(BASE.resolve()):
        raise ValueError("請指定原廠執行檔，不能以本工具本身為目標")
    if args.agent == "antigravity":
        parts = [
            p.strip('"')
            for p in os.environ.get("PATH", os.defpath).split(os.pathsep)
            if p
        ]
        if sys.platform == "win32":
            parts = [p for p in parts if p.strip()]
        if any(not Path(p).is_absolute() for p in parts):
            raise ValueError("請先移除 PATH 中的空白或相對目錄")
        value = os.pathsep.join([str(launcher.parent), *parts])
    else:
        value = platforms.command_value(launcher)
    return dict(
        agent=args.agent,
        workspaces=list(map(str, folders)),
        executable=command[0],
        **({"prefix": command[1:]} if len(command) > 1 else {}),
        value=value,
    )


def prepare(root, config):
    root.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        folder = Path(tmp) / "new"
        (folder / "bin").mkdir(parents=True, mode=0o700)
        bundle(folder / "router.pyz")
        (folder / "config.json").write_text(json.dumps(config), encoding="utf-8")
        (folder / "off").touch()
        shim = platforms.launcher(folder, AGENTS[config["agent"]])
        platforms.write_launcher(
            shim, [sys.executable, "-I", "-B", "-X", "utf8", str(root / "router.pyz")]
        )
        folder.rename(root)


def run(args):
    if sys.platform not in {"linux", "darwin", "win32"}:
        raise ValueError("此安裝器支援 Linux、macOS 與 Windows")
    root = BASE / args.agent
    flag = root / "off"
    path = root / "config.json"
    if args.action in ("plan", "install"):
        wanted = plan(args, root)
        if args.action == "plan":
            print(
                json.dumps(
                    {k: v for k, v in wanted.items() if k != "value"},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            print("預覽完成，未修改 Orca。")
            return
    if path.is_file():
        config = json.loads(path.read_text(encoding="utf-8"))
        if config["agent"] != args.agent:
            raise ValueError("代理設定與安裝目錄不一致")
    elif args.action == "install" and not root.exists():
        config = wanted
        if sync(args, config, "status") != "disconnected":
            raise ValueError("已存在同名啟動設定，未覆寫")
        prepare(root, config)
    elif not root.exists() and args.action in ("remove", "status", "clean"):
        print("沒有本機安裝紀錄")
        return
    else:
        raise ValueError("請核對本機安裝目錄")
    if args.action == "clean":
        if not flag.is_file() or sync(args, config, "status") != "disconnected":
            raise ValueError("請先 remove 還原啟動設定並關閉原分頁")
        files = [
            platforms.launcher(root, AGENTS[args.agent]),
            root / "router.pyz",
            path,
            flag,
        ]
        expected = set(files + [root / "bin"])
        if (
            root.is_symlink()
            or set(root.rglob("*")) != expected
            or any(f.is_symlink() for f in expected)
        ):
            raise ValueError("目錄有其他內容，未清除")
        # Windows 會鎖住使用中的執行檔。先處理入口，失敗時保留全部設定以供重試。
        try:
            files[0].unlink()
        except PermissionError as exc:
            raise ValueError(
                "無法移除啟動器，請關閉該代理的舊分頁並核對檔案權限後重試 clean"
            ) from exc
        for file in files[1:]:
            file.unlink()
        (root / "bin").rmdir()
        root.rmdir()
        print("已清除代理入口", args.agent)
        return
    if args.action == "off":
        flag.touch()
    elif args.action == "on":
        if sync(args, config, "status") != "connected":
            raise ValueError("請先以 install 連接 Orca")
        flag.unlink(missing_ok=True)
    elif args.action == "install":
        if config != wanted:
            raise ValueError("既有安裝參數不同，請先移除原有設定")
        if not (root / "router.pyz").is_file() or not os.access(
            platforms.launcher(root, AGENTS[args.agent]), os.X_OK
        ):
            raise ValueError("安裝檔不完整，未啟動代理")
        sync(args, config, "install")
        flag.unlink(missing_ok=True)
    elif args.action == "remove":
        sync(args, config, "remove")
        flag.touch()
        print("已還原啟動設定。舊分頁關閉後才可清除本機目錄", root)
        return
    elif args.action == "status":
        print(
            "已連接 Orca"
            if sync(args, config, "status") == "connected"
            else "未連接 Orca"
        )
    paused = flag.exists() or (Path.home() / ".config/prompt-model-router/off").exists()
    print(args.agent, "已暫停" if paused else "自動選檔已開啟")
    print("工作區", *config["workspaces"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("plan", "install", "status", "on", "off", "remove", "clean")
    )
    parser.add_argument("--agent", choices=(*AGENTS, "all"), required=True)
    parser.add_argument("--workspace", type=Path, action="append")
    parser.add_argument("--executable")
    parser.add_argument("--client", type=Path)
    options = parser.parse_args()
    if options.agent == "all" and options.executable:
        parser.error("--agent all 不能搭配 --executable")
    failed = []
    for agent in AGENTS if options.agent == "all" else (options.agent,):
        try:
            run(argparse.Namespace(**{**vars(options), "agent": agent}))
        except (
            OSError,
            ValueError,
            KeyError,
            sqlite3.Error,
            subprocess.SubprocessError,
        ) as error:
            failed.append(f"{agent}: {error}")
    if failed:
        parser.exit(1, "未完成，請核對設定。\n" + "\n".join(failed) + "\n")
