"""在獨立家目錄執行正式 orcad 和安裝器。代理回覆由離線測試程式產生。"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import threading
from uuid import uuid4

import runtime

HERE = Path(__file__).resolve().parent
INSTALLER = HERE.parents[1] / "scripts/orca/setup.py"
sys.path.insert(0, str(INSTALLER.parent))
import platforms  # noqa: E402

LEVELS = {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "Extra High"}
CASES = [
    ("翻譯成英文", "low"),
    ("新增單元測試", "medium"),
    ("撰寫正式環境的資料庫遷移腳本", "high"),
    ("排查多執行緒偶發的競態條件", "xhigh"),
    ("繼續", "xhigh"),
    ("[手動] 翻譯成英文", "high"),
    ("翻譯成英文", "low"),
    ("翻譯成英文", "high"),
    ("翻譯成英文", "low"),
]


def isolate(root):
    home = root / "使用者 測試"
    project = home / "專案 路徑"
    project.mkdir(parents=True)
    keep = {
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "COMSPEC",
        "TEMP",
        "TMP",
        "TMPDIR",
        "WINDIR",
        "PATHEXT",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMDATA",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "USER",
        "USERNAME",
        "SHELL",
        "PATH",
        "LANG",
    }
    for key in list(os.environ):
        if key.upper() not in keep:
            del os.environ[key]
    os.environ.update(
        HOME=str(home),
        USERPROFILE=str(home),
        APPDATA=str(home / "Roaming"),
        LOCALAPPDATA=str(home / "Local"),
        CODEX_HOME=str(home / ".codex"),
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8",
    )
    for folder in ("Roaming", "Local", "bin", ".codex"):
        (home / folder).mkdir()
    os.environ["PATH"] = str(home / "bin") + os.pathsep + os.environ["PATH"]
    assert platforms.install_dir().is_relative_to(home)
    assert platforms.profile().is_relative_to(home)
    (home / ".codex/models_cache.json").write_text(
        json.dumps(
            {
                "models": [
                    dict(
                        slug="fixture",
                        supported_reasoning_levels=[
                            dict(effort=level) for level in LEVELS
                        ],
                    )
                ]
            }
        )
    )
    return project


@contextmanager
def server(root, program):
    log = root / "server.log"
    with log.open("wb") as output:
        proc = subprocess.Popen(
            [
                *program,
                "--no-pairing",
                "--bind",
                "127.0.0.1",
                "--port",
                "0",
                "--refuse-public",
                "--json",
            ],
            cwd=PROJECT,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=output,
            env={
                **os.environ,
                "ORCA_USER_DATA_PATH": str(platforms.profile()),
                "ORCA_USER_DATA": str(platforms.profile()),
            },
        )
    try:
        for _ in range(180):
            for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith('{"type":"orca_server_ready"') and line.endswith(
                    "}"
                ):
                    yield json.loads(line)["runtimeId"]
                    return
            if proc.poll() is not None:
                break
            time.sleep(0.25)
        raise RuntimeError("Orca 未就緒")
    except Exception:
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines()[
            -18:
        ]:
            if not line.startswith("{"):
                print(line[:260])
        raise
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def run(*args):
    p = subprocess.run(
        args, cwd=PROJECT, text=True, encoding="utf-8", capture_output=True, timeout=50
    )
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout)[:900])
    return p.stdout


def cli(*args):
    response = json.loads(run(NODE, BACKEND / "out/cli/index.js", *args, "--json"))
    assert response["ok"], response.get("error")
    assert response["_meta"]["runtimeId"] == RUNTIME
    return response["result"]


def setup(agent, action):
    return run(
        sys.executable,
        "-I",
        "-X",
        "utf8",
        INSTALLER,
        action,
        "--client",
        CLIENT,
        "--agent",
        agent,
        "--workspace",
        PROJECT,
    )


def check(agent, ask):
    for i, (prompt, level) in enumerate(CASES):
        if i == 7:
            setup(agent, "off")
        if i == 8:
            setup(agent, "on")
        answer = ask(prompt)
        assert " ".join(answer.split()) == f"**推理等級｜{LEVELS[level]}** {level}", (
            i,
            answer,
        )
    print(agent, "通過 9 回合，已核對標籤及代理實收檔位", flush=True)


def protocol(agent, launcher):
    args = (
        ["app-server"]
        if agent == "codex"
        else ["--input-format", "stream-json", "--output-format", "stream-json"]
    )
    with subprocess.Popen(
        [launcher, *args],
        cwd=PROJECT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ) as p:
        timeout = threading.Timer(60, p.kill)
        timeout.start()

        def request(data):
            print(json.dumps(data), file=p.stdin, flush=True)
            return json.loads(p.stdout.readline())

        try:
            if agent == "codex":
                request(
                    dict(
                        id=1,
                        method="initialize",
                        params=dict(clientInfo=dict(name="orca_desktop")),
                    )
                )
                request(
                    dict(
                        id=2,
                        method="thread/start",
                        params=dict(cwd=str(PROJECT), model="fixture"),
                    )
                )
                thread = str(uuid4())

                def ask(prompt):
                    params = dict(
                        threadId=thread,
                        clientUserMessageId=str(uuid4()),
                        input=[dict(type="text", text=prompt)],
                        effort="high",
                        collaborationMode=dict(
                            mode="default",
                            settings=dict(model="fixture", reasoning_effort="high"),
                        ),
                    )
                    return request(dict(id=3, method="turn/start", params=params))[
                        "params"
                    ]["item"]["text"]
            else:
                request(
                    dict(
                        type="control_request",
                        request_id="init",
                        request=dict(subtype="initialize"),
                    )
                )

                def ask(prompt):
                    message = request(dict(type="user", message=dict(content=prompt)))
                    assert json.loads(p.stdout.readline())["type"] == "result"
                    return message["message"]["content"][0]["text"]

            check(agent, ask)
        finally:
            timeout.cancel()
            p.stdin.close()
        assert p.wait(timeout=10) == 0


def chat(agent):
    session = None
    assert cli("agent", "models", "--worktree", "current", "--agent", agent)["models"]

    def ask(prompt):
        nonlocal session
        if not session:
            outcome = cli(
                "agent",
                "launch",
                "--worktree",
                "current",
                "--surface",
                "chat",
                "--agent",
                agent,
                "--model",
                "gemini-4-neon",
                "--effort",
                "high",
                "--prompt",
                prompt,
            )["outcome"]
            assert outcome["kind"] == "structured"
            session = "orca_session_id:" + outcome["sessionId"]
        else:
            cli("agent", "send", session, prompt)
        for _ in range(45):
            last = cli("agent", "list")["agents"][0]
            if last["state"] == "done":
                return last["lastAssistantMessage"]
            time.sleep(0.25)
        raise RuntimeError("聊天未完成 " + last["state"])

    check(agent, ask)
    history = cli("agent", "read", session, "--limit", "30")
    assert json.dumps(history, ensure_ascii=False).count("推理等級｜") == len(CASES)


def cycle(agent, name):
    print("驗收", agent, flush=True)
    root = platforms.install_dir() / agent
    exe = platforms.launcher(Path.home(), name)
    platforms.write_launcher(
        exe, [sys.executable, "-I", "-X", "utf8", str(HERE / "agent.py"), agent]
    )
    setup(agent, "plan")
    assert not root.exists()
    setup(agent, "install")
    assert "已連接 Orca" in setup(agent, "status")
    if agent == "antigravity":
        chat(agent)
    else:
        protocol(agent, platforms.launcher(root, name))
    setup(agent, "remove")
    assert "未連接 Orca" in setup(agent, "status")
    print(agent, "已還原 Orca", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp).resolve()
        NODE, BACKEND, CLIENT = runtime.prepare(root)
        PROJECT = isolate(root)
        agents = {"codex": "codex", "claude": "claude", "antigravity": "agy"}
        with server(root, [NODE, BACKEND / "orcad.js"]) as RUNTIME:
            cli("repo", "add", "--kind", "folder", "--path", PROJECT)
            for agent, name in agents.items():
                cycle(agent, name)

        # remove 只還原設定。先結束舊聊天，再從重開的測試服務核對落盤結果並清理。
        with server(root, [NODE, BACKEND / "orcad.js"]) as RUNTIME:
            for agent in agents:
                assert "未連接 Orca" in setup(agent, "status")
                setup(agent, "clean")
                assert not (platforms.install_dir() / agent).exists()
                print(agent, "重啟後已核對並清理入口", flush=True)
