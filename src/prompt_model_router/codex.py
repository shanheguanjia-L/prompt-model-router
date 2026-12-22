"""pmr codex：照常用官方 Codex 畫面，每一題自動調推理等級，也可以換模型。

官方畫面用 --remote 連到這裡，這裡再接官方的 codex app-server。登入由官方程式自己保管，
這裡只改每一題 turn/start 的等級與模型欄位，其他訊息原樣轉交。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading

from . import config
from .effort import LEVELS
from .labels import ReplyLabel
from .session import Session, nearest
from .switching import Switch, match

TOKEN = "PMR_CODEX_TOKEN"
LIMIT = 256 * 1024 * 1024
# 判斷難度用的臨時對話不需要任何工具。
_PLAIN = {"mcp_servers": {}, "web_search": "disabled", "skills.include_instructions": False,
          **{"features." + name: False for name in (
              "hooks", "plugins", "apps", "memories", "shell_tool", "unified_exec", "multi_agent",
              "multi_agent_v2", "goals", "code_mode", "view_image", "image_generation")}}
_ANSWER = dict(type="object", properties=dict(level=dict(type="integer", enum=[1, 2, 3, 4])),
               required=["level"], additionalProperties=False)


def _catalog():
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    return json.loads((home / "models_cache.json").read_bytes())["models"]


def supported(model) -> set:
    """模型收得下的推理等級。model 為 None 時取所有列出模型的交集。"""
    try:
        choices = [{v["effort"] for v in m["supported_reasoning_levels"]} for m in _catalog()
                   if (m["slug"] == model if model else m.get("visibility") == "list")]
        return set.intersection(*choices) if choices else set()
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def models() -> list:
    """Codex 目前列出的模型，供自動換模型挑版本。"""
    return [m["slug"] for m in _catalog() if m.get("visibility") == "list"]


def text_of(items) -> str:
    return "\n".join(b["text"] for b in items or [] if isinstance(b, dict) and b.get("type") == "text"
                     and isinstance(b.get("text"), str)).strip()


class Turns:
    """一條連線上每段對話的難度與模型。"""

    def __init__(self, settings):
        self.settings = settings
        self.talks, self.switches = {}, {}
        self.label = ReplyLabel()
        self.label.language = settings.get("language")
        self.label.heard = self.heard

    def heard(self, thread, text):
        if thread in self.talks:
            self.talks[thread].heard(text)

    def switch_model(self, thread, verdict, model, resumed):
        """畫面每題都送選單上的模型，所以逐題改成這段對話正在用的。"""
        if thread not in self.switches:
            table = self.settings["models"].get("codex")
            self.switches[thread] = Switch(table if self.settings.get("switching") else None, resumed)
        switch = self.switches[thread]
        if switch.base and model not in (switch.base, switch.now):
            switch.stop()
        if verdict.manual:
            switch.stop()
        if switch.stopped:
            return model
        try:
            want = switch.pick(verdict.level, verdict.reason, model, models())
        except (OSError, ValueError, KeyError):
            want = model
        if want != model and not supported(want):
            switch.stop()
            return model
        if switch.base and not switch.stopped:
            self.label.model = want, want != switch.base
        return want

    def rewrite(self, params, text, model, resumed) -> bool:
        """改寫一題的 turn/start 參數。回傳有沒有改。"""
        self.label.model = None
        mode = params.get("collaborationMode") or {}
        inner = mode.get("settings") if isinstance(mode.get("settings"), dict) else {}
        model = inner.get("model") or params.get("model") or model
        allowed = supported(model)
        if not allowed:
            return False
        # 使用者選了 Ultra 之類的特殊檔位，照他的。
        if any(v not in (*LEVELS, "max", None) for v in (params.get("effort"), inner.get("reasoning_effort"))):
            return False
        thread = params["threadId"]
        talk = self.talks.get(thread)
        if talk is None:
            talk = self.talks[thread] = Session(self.settings, resumed)
        verdict = talk.assess(text)
        if not verdict.level:
            return False
        want = self.switch_model(thread, verdict, model, resumed)
        if verdict.manual:
            initial = inner.get("reasoning_effort") or params.get("effort")
            if initial in LEVELS:
                talk.anchor = initial
            return False
        if want != model:
            if inner:
                inner["model"] = want
            if params.get("model") or not inner:
                params["model"] = want
            allowed = supported(want)
        chosen = nearest(verdict.level, allowed)
        if chosen is None:
            return False
        params["effort"] = chosen
        if inner:
            inner["reasoning_effort"] = chosen
        return True


class Link(Turns):
    """官方畫面與官方 app-server 之間的一條連線。"""

    def __init__(self, settings, send):
        super().__init__(settings)
        self.send = send
        self.starting, self.fresh = {}, {}
        self.thread = self.shown = None
        self.waiting, self.judge = {}, {}
        self.count = 0
        chosen = settings.get("classifier") or {}
        if chosen.get("type") == "own":
            settings["classifier"] = {"timeout": 15, **chosen, "ask": self.ask}

    # 畫面 → app-server
    def outgoing(self, raw: bytes) -> bytes:
        if not any(tag in raw[:400] for tag in (b'"thread/start"', b'"turn/start"')):
            return raw
        data = json.loads(raw)
        p = data.get("params") or {}
        if data.get("method") == "thread/start":
            if not p.get("ephemeral") and p.get("threadSource") in (None, "user"):
                self.starting[data["id"]] = p.get("model")
            return raw
        # 產生標題之類的背景小題沒有使用者訊息編號，或指定了輸出格式。
        if data.get("method") != "turn/start" or p.get("outputSchema") is not None:
            return raw
        if not p.get("clientUserMessageId") and p.get("turnTrigger") not in ("user", "exec"):
            return raw
        self.shown = p["threadId"]
        resumed = self.shown not in self.fresh
        if not resumed:
            self.thread = self.shown
        text = text_of(p.get("input"))
        if not self.rewrite(p, text, self.fresh.get(self.shown), resumed):
            return raw
        return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()

    # app-server → 畫面。回傳 None 代表這則是判斷難度用的，不給畫面看。
    def incoming(self, raw: bytes):
        if self.judge and any(t.encode() in raw for t in self.judge):
            if self._judged(json.loads(raw)):
                return None
        if self.waiting and b'"pmr-' in raw[:200]:
            data = json.loads(raw)
            box = self.waiting.get(data.get("id"))
            if box and "method" not in data:
                box["reply"] = data.get("result")
                if "thread" in (data.get("result") or {}):
                    # 後續通知可能緊接著到，要在這裡就登記。
                    self.judge[data["result"]["thread"]["id"]] = box
                box["ready"].set()
                return None
        if self.starting and b'"result"' in raw:
            data = json.loads(raw)
            if data.get("id") in self.starting and "method" not in data:
                asked = self.starting.pop(data["id"])
                result = data.get("result") or {}
                if result.get("thread"):
                    self.fresh[result["thread"]["id"]] = result.get("model") or asked
        elif b'"thread/started"' in raw[:200] and self.waiting:
            # 臨時對話的開始通知可能比回應早到。
            info = json.loads(raw)["params"]["thread"]
            if info.get("ephemeral") and info.get("cwd") == self._cwd():
                return None
        return self.label.forward(raw, self.shown)

    @staticmethod
    def _cwd():
        return tempfile.gettempdir()

    def _judged(self, data) -> bool:
        p = data.get("params") or {}
        thread = p.get("threadId") or (p.get("thread") or {}).get("id")
        box = self.judge.get(thread)
        if not box:
            return False
        method = data.get("method")
        if method and "id" in data:
            # 判斷難度不需要任何動作，全部拒絕。
            self.send(json.dumps(dict(id=data["id"], error=dict(code=-32601, message="not available"))).encode())
        if method == "item/completed" and p["item"].get("type") == "agentMessage":
            box["text"] = p["item"].get("text")
        elif method == "turn/completed":
            box["done"].set()
        return True

    def _call(self, method, params, box, timeout):
        self.count += 1
        ident = f"pmr-{self.count}"
        box["ready"] = threading.Event()
        box["reply"] = None
        self.waiting[ident] = box
        try:
            self.send(json.dumps(dict(id=ident, method=method, params=params), ensure_ascii=False).encode())
            if not box["ready"].wait(timeout) or box["reply"] is None:
                raise RuntimeError("沒有回應")
            return box["reply"]
        finally:
            self.waiting.pop(ident, None)

    def ask(self, system, data, timeout):
        """開一段不存檔的對話，用 Codex 自己的小模型判斷難度。"""
        ladder = (self.settings["models"].get("codex") or {}).get("ladder") or []
        model = self.settings["classifier"].get("model") or next(filter(None, (match(n, models()) for n in ladder)))
        box = dict(done=threading.Event(), text=None)
        thread = None
        try:
            made = self._call("thread/start", dict(
                model=model, ephemeral=True, cwd=self._cwd(), approvalPolicy="never", sandbox="read-only",
                baseInstructions=system, developerInstructions="", environments=[], config=_PLAIN,
                threadSource="thread_title"), box, timeout)
            thread = made["thread"]["id"]
            self._call("turn/start", dict(threadId=thread, input=[dict(type="text", text=data)],
                                          effort="low", outputSchema=_ANSWER), box, timeout)
            if not box["done"].wait(timeout):
                return None
            return str(json.loads(box["text"])["level"])
        finally:
            if thread:
                self.send(json.dumps(dict(id="pmr-end", method="thread/unsubscribe",
                                          params=dict(threadId=thread))).encode())


# 以下是 WebSocket。只給本機的 Codex 畫面連，所以只做它用得到的部分。
def frame(data: bytes, kind: int = 1) -> bytes:
    size = len(data)
    head = (bytes([size]) if size < 126 else b"\x7e" + struct.pack(">H", size) if size < 65536
            else b"\x7f" + struct.pack(">Q", size))
    return bytes([0x80 | kind]) + head + data


def _exactly(stream, size) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise EOFError
    return data


def read_message(stream, pong) -> bytes:
    """讀一則完整訊息。對方關閉時丟出 EOFError。"""
    whole = b""
    while True:
        first, second = _exactly(stream, 2)
        kind, size = first & 15, second & 127
        if size == 126:
            size = struct.unpack(">H", _exactly(stream, 2))[0]
        elif size == 127:
            size = struct.unpack(">Q", _exactly(stream, 8))[0]
        if not second & 128 or len(whole) + size > LIMIT:
            raise EOFError
        key = _exactly(stream, 4)
        data = _exactly(stream, size)
        mask = (key * (size // 4 + 1))[:size]
        data = (int.from_bytes(data, "big") ^ int.from_bytes(mask, "big")).to_bytes(size, "big")
        if kind == 8:
            raise EOFError
        if kind == 9:
            pong(data)
        elif kind in (0, 1, 2):
            whole += data
            if first & 128:
                return whole


def shake(stream, token) -> bytes:
    """核對通行碼並回傳握手回應。不合就丟出 PermissionError。"""
    stream.readline(8192)
    headers = {}
    while line := stream.readline(8192).strip():
        name, _, value = line.decode("latin-1").partition(":")
        headers[name.lower()] = value.strip()
    if not hmac.compare_digest(headers.get("authorization", "").encode(), b"Bearer " + token.encode()):
        raise PermissionError
    key = headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
    accept = base64.b64encode(hashlib.sha1(key.encode()).digest()).decode()
    return ("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode()


class Bridge:
    def __init__(self, command, token):
        self.command, self.token = command, token
        self.thread = None

    def serve(self, conn):
        with conn, conn.makefile("rb") as stream:
            try:
                conn.sendall(shake(stream, self.token))
            except (PermissionError, KeyError, OSError):
                return
            env = {k: v for k, v in os.environ.items() if k != TOKEN}
            # 自成一組，使用者在畫面按 Ctrl+C 不會連帶中斷它。
            with subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=env, start_new_session=True) as child:
                self._pump(conn, stream, child)

    def _pump(self, conn, stream, child):
        writing, sending = threading.Lock(), threading.Lock()

        def to_server(data):
            with writing:
                child.stdin.write(data.replace(b"\n", b" ") + b"\n")
                child.stdin.flush()

        def to_screen(data, kind=1):
            with sending:
                conn.sendall(frame(data, kind))

        link = Link(config.load_own(), to_server)

        def back():
            try:
                for line in child.stdout:
                    line = line.rstrip(b"\r\n")
                    try:
                        shown = link.incoming(line)
                    except Exception:
                        shown = line
                    if shown is not None:
                        to_screen(shown.rstrip(b"\n"))
                to_screen(b"", 8)
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        reader = threading.Thread(target=back, daemon=True)
        reader.start()
        try:
            while True:
                data = read_message(stream, lambda ping: to_screen(ping, 10))
                try:
                    data = link.outgoing(data)
                except Exception:
                    pass
                self.thread = link.shown or self.thread
                to_server(data)
        except (EOFError, OSError):
            pass
        finally:
            try:
                child.stdin.close()
            except OSError:
                pass
            try:
                child.wait(5)
            except subprocess.TimeoutExpired:
                child.terminate()


def run(arguments) -> int:
    codex = shutil.which("codex")
    if not codex:
        print("找不到 codex。請先安裝並登入官方的 Codex CLI。", file=sys.stderr)
        return 1
    token = secrets.token_urlsafe(32)
    bridge = Bridge([codex, "app-server"], token)
    with socket.create_server(("127.0.0.1", 0)) as server:
        def accept():
            while True:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                threading.Thread(target=bridge.serve, args=(conn,), daemon=True).start()

        threading.Thread(target=accept, daemon=True).start()
        address = f"ws://127.0.0.1:{server.getsockname()[1]}"
        with subprocess.Popen([codex, "--remote", address, "--remote-auth-token-env", TOKEN, *arguments],
                              env={**os.environ, TOKEN: token}) as screen:
            while True:
                try:
                    code = screen.wait()
                    break
                except KeyboardInterrupt:
                    # Ctrl+C 由官方畫面自己處理。
                    continue
    if bridge.thread:
        print(f"要接著聊，請輸入：pmr codex resume {bridge.thread}（上面那個 ws:// 位址已經關閉）", file=sys.stderr)
    return code
