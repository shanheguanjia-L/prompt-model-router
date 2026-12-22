"""Orca 原生聊天。只在一般使用者訊息前設定該對話的推理等級。"""

import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
from uuid import uuid4

from .scope import LIMIT, in_scope, ROOT


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"


class Pipe:
    def __init__(self, child, agent, roots, command=None, resumed=False):
        from prompt_model_router import config
        from .chat import Claude, Antigravity
        from .codex import Router

        settings = config.load()
        # 分級器用本機 Claude 時，沿用安裝時記下的原廠執行檔。
        if agent == "claude" and command:
            settings["classifier"].setdefault("executable", command)

        self.child = child
        self.claude = agent == "claude"
        self.codex = agent == "codex"
        self.prefix = "effort-" + uuid4().hex + "-"
        self.seq = 0
        self.waiting = {}
        if self.codex:
            self.router = Router(Path.cwd().resolve(), settings)
        elif self.claude:
            self.router = Claude(self.rpc, settings, resumed)
        else:
            self.router = Antigravity(
                self.rpc, lambda cwd: in_scope(cwd, roots), settings
            )

    def write(self, data):
        view = memoryview(data)
        while view:
            view = view[self.child.stdin.write(view) :]

    def rpc(self, method, params):
        self.seq += 1
        ident = self.prefix + str(self.seq)
        ready = threading.Event()
        values = []
        self.waiting[ident] = (ready, values)
        try:
            data = (
                {
                    "type": "control_request",
                    "request_id": ident,
                    "request": {"subtype": method, **params},
                }
                if self.claude
                else {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}
            )
            self.write(encode(data))
            if not ready.wait(3) or not values or values[0] is None:
                raise RuntimeError("代理未確認推理設定")
            return values[0]
        finally:
            self.waiting.pop(ident, None)

    def control(self, data):
        if self.claude:
            if data.get("type") != "control_response":
                return False
            reply = data.get("response", {})
            ident = reply.get("request_id")
            val = (
                (reply.get("response") or {})
                if reply.get("subtype") == "success"
                else None
            )
        else:
            if "method" in data:
                return False
            ident = data.get("id")
            val = data.get("result")
        if not isinstance(ident, str) or not ident.startswith(self.prefix):
            return False
        req = self.waiting.get(ident)
        if req:
            ready, values = req
            values.append(val)
            ready.set()
        return True

    def receive(self):
        try:
            with io.BufferedReader(self.child.stdout) as stream:
                while raw := stream.readline(LIMIT + 1):
                    if len(raw) <= LIMIT and raw.endswith(b"\n"):
                        try:
                            if self.codex:
                                raw = self.router.reply(raw)
                            else:
                                data = json.loads(raw)
                                if self.control(data):
                                    continue
                                if self.router.outgoing(data):
                                    raw = encode(data)
                        except Exception:
                            pass
                    sys.stdout.buffer.write(raw)
                    while raw and not raw.endswith(b"\n"):
                        raw = stream.readline(LIMIT + 1)
                        sys.stdout.buffer.write(raw)
                    sys.stdout.buffer.flush()
        except (OSError, ValueError):
            if self.child.poll() is None:
                self.child.terminate()
        finally:
            for ready, _ in list(self.waiting.values()):
                ready.set()

    def send(self):
        # 使用阻塞讀取的專用執行緒，Windows 不支援對匿名管線使用 poll。
        pending = bytearray()
        passthrough = False
        while self.child.poll() is None:
            chunk = os.read(0, 65536)
            if not chunk:
                self.write(pending)
                return
            for part in chunk.splitlines(keepends=True):
                if passthrough or len(pending) + len(part) > LIMIT:
                    self.write(pending)
                    pending.clear()
                    self.write(part)
                    passthrough = not part.endswith(b"\n")
                    continue
                pending.extend(part)
                if part.endswith(b"\n"):
                    try:
                        if self.codex:
                            pending = bytearray(self.router.process(bytes(pending)))
                        else:
                            self.router.incoming(json.loads(pending))
                    except Exception:
                        if not self.codex:
                            self.router.current = None
                    # 原始訊息僅送出一次，控制要求逾時也不重送。
                    self.write(pending)
                    pending.clear()

    def pump(self):
        try:
            self.send()
        except (OSError, ValueError):
            pass
        finally:
            self.child.stdin.close()

    def run(self):
        reader = threading.Thread(target=self.receive, daemon=True)
        writer = threading.Thread(target=self.pump, daemon=True)
        reader.start()
        writer.start()
        result = self.child.wait()
        reader.join(3)
        return result


def start():
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    agent, roots = config["agent"], config["workspaces"]
    argv = [config["executable"], *config.get("prefix", ()), *sys.argv[1:]]
    if agent == "codex":
        eligible = argv[-1] == "app-server" and in_scope(Path.cwd(), roots)
    elif agent == "claude":
        args = " " + " ".join(sys.argv[1:]).replace("=", " ") + " "
        eligible = (
            " --input-format stream-json " in args
            and " --output-format stream-json " in args
        )
        eligible = (
            eligible and " --json-schema " not in args and in_scope(Path.cwd(), roots)
        )
    elif agent == "antigravity":
        shim = str(ROOT / "bin")
        os.environ["PATH"] = os.pathsep.join(
            part
            for part in os.environ.get("PATH", os.defpath).split(os.pathsep)
            if os.path.normcase(part) != os.path.normcase(shim)
        )
        eligible = "acp" in argv[1:3] and "--worker" not in argv
    else:
        raise ValueError("未知代理")
    if not eligible:
        if sys.platform == "win32":
            return subprocess.call(
                argv, stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr
            )
        os.execv(argv[0], argv)
    with subprocess.Popen(
        argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
    ) as child:

        def stop(sig, frame):
            child.send_signal(sig)

        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
            if hasattr(signal, name):
                signal.signal(getattr(signal, name), stop)
        resumed = any(
            a.split("=")[0] in ("--resume", "-r", "--continue", "-c")
            for a in sys.argv[1:]
        )
        command = [config["executable"], *config.get("prefix", ())]
        return Pipe(child, agent, roots, command, resumed).run()
