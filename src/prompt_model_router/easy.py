"""給不熟電腦的人（或代替他操作的 AI）用：一行設定、開機自動啟動、白話檢查。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from xml.sax.saxutils import escape

from . import config, serve
from .classifier import LEVELS

NAME = "prompt-model-router"
MEANING = {401: "金鑰不對或沒填。請在你的 AI 工具設定裡重新貼上金鑰",
           402: "帳戶餘額不足，請到模型服務的網站儲值",
           403: "這把金鑰沒有權限使用這個模型",
           404: "模型服務找不到這個模型，通常是模型名稱打錯",
           429: "用量到上限或送太快，等一下再試，或到模型服務的網站看額度",
           502: "連不到模型服務，請檢查網路和網址"}


def _edit(change) -> dict:
    """改設定檔的一部分，其他設定保留。原檔先備份。change 收到目前內容，回傳要換掉的欄位。"""
    file = config.path()
    value, backup = {}, None
    if file.exists():
        value = json.loads(file.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("設定檔最外層需為物件")
        backup = file.with_name(file.name + time.strftime(".bak-%Y%m%d-%H%M%S"))
    value = {**value, **change(value)}
    if backup:
        shutil.copy2(file, backup)
    file.parent.mkdir(parents=True, exist_ok=True)
    draft = file.with_name(file.name + ".new")
    draft.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(draft, file)
    return dict(path=str(file), backup=str(backup) if backup else None)


def setup(names: dict, upstream=None) -> dict:
    """把轉接服務要用的模型名稱寫進設定檔。"""
    def change(value):
        chosen = {**value.get("serve", {}), "levels": {k: v for k, v in names.items() if v}}
        if upstream:
            chosen["upstream"] = upstream
        serve.options(dict(serve=chosen))
        return dict(serve=chosen)

    return _edit(change)


def switch(on: bool) -> dict:
    """pmr codex、pmr gemini 要不要自動換模型。"""
    return dict(switching=on, **_edit(lambda value: dict(switching=on)))


def _command() -> list:
    # 單一檔案版要用那個檔案啟動，安裝版用模組啟動。
    here = Path(sys.argv[0]).resolve()
    run = [str(here)] if here.suffix == ".pyz" else ["-m", "prompt_model_router"]
    return [sys.executable, *run, "serve"]


def autostart_file(platform: str, home: Path):
    if platform == "darwin":
        return home / "Library/LaunchAgents" / f"{NAME}.plist"
    if platform == "win32":
        return home / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup" / f"{NAME}.vbs"
    return home / ".config/systemd/user" / f"{NAME}.service"


def autostart_text(platform: str, command: list, custom=None) -> str:
    if platform == "darwin":
        items = "".join(f"<string>{escape(part)}</string>" for part in command)
        env = (f"<key>EnvironmentVariables</key><dict><key>PMR_CONFIG</key><string>{escape(custom)}</string></dict>"
               if custom else "")
        return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict>'
                f"<key>Label</key><string>{NAME}</string><key>ProgramArguments</key><array>{items}</array>{env}"
                "<key>RunAtLoad</key><true/><key>KeepAlive</key><true/></dict></plist>\n")
    if platform == "win32":
        line = subprocess.list2cmdline(command).replace('"', '""')
        env = (f'shell.Environment("Process")("PMR_CONFIG") = "{custom}"\n' if custom else "")
        # 0 代表不顯示黑色視窗。
        return f'Set shell = CreateObject("WScript.Shell")\n{env}shell.Run "{line}", 0, False\n'
    quoted = " ".join('"' + p.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"' for p in command)
    env = f'Environment="PMR_CONFIG={custom}"\n' if custom else ""
    return (f"[Unit]\nDescription={NAME}\n\n[Service]\n{env}ExecStart={quoted}\nRestart=always\nRestartSec=3\n\n"
            "[Install]\nWantedBy=default.target\n")


def _secrets(settings: dict) -> list:
    """設定用到哪些環境變數。開機啟動的程序讀不到使用者終端機裡設的變數。"""
    names = {target["api_key_env"] for target in serve.options(settings)["levels"].values()}
    judge = settings.get("classifier") or {}
    if judge.get("type") in ("anthropic", "openai"):
        names.add(judge.get("api_key_env") or ("ANTHROPIC_API_KEY" if judge["type"] == "anthropic" else None))
    return sorted(name for name in names if name)


def _stop(port: int):
    """請執行中的服務自己結束，並等它放開埠。"""
    base = f"http://127.0.0.1:{port}/v1"
    if not _get(base + "/pmr-status"):
        return
    request = urllib.request.Request(base + "/pmr-stop", data=b"{}", headers={"content-type": "application/json"})
    try:
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5).close()
    except OSError:
        pass
    for _ in range(20):
        if not _get(base + "/pmr-status"):
            return
        time.sleep(0.25)


def autostart(on: bool) -> dict:
    platform = "linux" if sys.platform.startswith("linux") else sys.platform
    file = autostart_file(platform, Path.home())
    settings = config.load()
    if on and _secrets(settings):
        raise ValueError("設定用到環境變數裡的金鑰（" + "、".join(_secrets(settings)) + "），開機啟動時讀不到。"
                         "請讓 AI 工具自己帶金鑰（拿掉 api_key_env），或自行安排啟動方式")
    if platform == "darwin":
        domain = f"gui/{os.getuid()}"
        stop, start = ["launchctl", "bootout", f"{domain}/{NAME}"], ["launchctl", "bootstrap", domain, str(file)]
    elif platform == "win32":
        stop, start = None, ["wscript", str(file)]
    else:
        stop = ["systemctl", "--user", "disable", "--now", file.name]
        start = ["systemctl", "--user", "enable", "--now", file.name]
    if stop and file.exists():
        subprocess.run(stop, capture_output=True)
    port = {**serve.DEFAULTS, **settings.get("serve", {})}["port"]
    _stop(port)
    if not on:
        file.unlink(missing_ok=True)
        return dict(autostart=False, file=str(file))
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(autostart_text(platform, _command(), str(config.path().absolute())),
                    encoding="utf-16" if platform == "win32" else "utf-8")
    if platform == "linux":
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True, capture_output=True)
    subprocess.run(start, check=True, capture_output=True)
    # 系統說已啟動不算數，要真的連得上才算。
    for _ in range(40):
        if _get(f"http://127.0.0.1:{port}/v1/pmr-status"):
            return dict(autostart=True, running=True, file=str(file))
        time.sleep(0.25)
    raise ValueError(f"已設定自動啟動，但服務沒有起來。請直接執行 pmr serve 看原因（也可能是埠 {port} 被別的程式用了）")


def _get(url):
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=5) as reply:
            return json.loads(reply.read())
    except (OSError, ValueError):
        return None


def check() -> tuple:
    """回傳 (是否正常, 白話說明清單)。不送出提示詞，不花額度。"""
    lines = []
    try:
        opt = serve.options(config.load())
    except ValueError as error:
        return False, [f"✗ 設定還沒完成：{error}"]
    lines.append("✓ 設定：" + "、".join(f"{level} 用 {opt['levels'][level]['model']}" for level in LEVELS))
    base = f"http://127.0.0.1:{opt['port']}/v1"
    state = _get(base + "/pmr-status")
    if not state:
        return False, [*lines, "✗ 轉接服務沒有在執行。執行 pmr autostart on 讓它現在啟動、以後開機也自動啟動"]
    lines.append(f"✓ 轉接服務執行中。AI 工具的網址填 {base}，模型填 {opt['model']}")
    if state["levels"] != {level: target["model"] for level, target in opt["levels"].items()}:
        return False, [*lines, "✗ 設定改過但服務還在用舊的。再執行一次 pmr autostart on"]
    last = state["last"]
    if not last:
        return True, [*lines, "… 還沒收到任何訊息。請在 AI 工具裡問一句話，再檢查一次"]
    if last["code"] >= 400:
        reason = MEANING.get(last["code"], "模型服務回報錯誤")
        return False, [*lines, f"✗ 最近一題失敗（{last['code']}）：{reason}"]
    return True, [*lines, f"✓ 最近一題成功：難度 {last['level']}，用了 {last['model']}"]
