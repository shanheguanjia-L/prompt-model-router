"""pmr gemini：用 Gemini，每一題自動調推理等級，也可以換模型。

- 有 GEMINI_API_KEY：開官方終端機畫面（Antigravity CLI 或 Gemini CLI），用官方支援的
  GOOGLE_GEMINI_BASE_URL 讓請求先經過這裡。
- 用 Google 帳號登入：官方畫面不能逐題調，改用官方的 ACP 介面（agy acp）開一個簡單的聊天視窗。
  登入由 agy 自己保管，這裡碰不到。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.request

from . import __version__, config, serve
from .effort import LEVELS
from .labels import EXISTING, NAMES, header
from .session import Session, nearest
from .switching import Switch, match

HOST = "https://generativelanguage.googleapis.com"
_CALL = re.compile(r"/models/([^/:]+):(streamGenerateContent|generateContent)$")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def table(settings) -> dict:
    return settings["models"].get("antigravity") or {}


# ---------- 金鑰：官方畫面 ----------

def messages(contents) -> list:
    """Gemini 的 contents 換成 serve 看得懂的樣子。工具結果與思考不算文字。"""
    result = []
    for item in contents or []:
        if not isinstance(item, dict):
            continue
        parts = item.get("parts")
        parts = parts if isinstance(parts, list) else [parts]
        text = "\n".join(p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str)
                         and not p.get("thought"))
        role = "assistant" if item.get("role") == "model" else "user"
        result.append(dict(role=role, content=EXISTING.sub("", text, count=1) if role == "assistant" else text))
    return result


def without_labels(contents):
    """標籤只給人看，送回模型前拿掉，還原成它原本的回覆。"""
    for item in contents or []:
        if isinstance(item, dict) and item.get("role") == "model":
            for part in item.get("parts") or []:
                if isinstance(part, dict) and isinstance(part.get("text"), str) and not part.get("thought"):
                    part["text"] = EXISTING.sub("", part["text"], count=1)
    return contents


def with_level(body: dict, level) -> dict:
    """設定思考等級。舊模型用 thinkingBudget，不混用。level 為 None 時不動。"""
    made = body.get("generationConfig") or {}
    think = made.get("thinkingConfig") or {}
    if level is None or "thinkingBudget" in think:
        return body
    return {**body, "generationConfig": {**made, "thinkingConfig": {**think, "thinkingLevel": level.upper()}}}


def stamp(line: bytes, text: str):
    """在一行回覆的第一段正式文字前加標籤。沒有文字就回傳 None。"""
    start = line.find(b"{")
    if start < 0:
        return None
    data = json.loads(line[start:])
    for candidate in data.get("candidates") or []:
        for part in (candidate.get("content") or {}).get("parts") or []:
            if part.get("text") and not part.get("thought"):
                part["text"] = text + part["text"]
                return line[:start] + json.dumps(data, ensure_ascii=False).encode() + b"\r\n"
    return None


class Chooser:
    """這個畫面裡每段對話的難度與模型。"""

    def __init__(self, settings, upstream):
        self.settings, self.upstream = settings, upstream
        self.available = None
        self.picked = None
        self.marked = None
        self.switching = bool(settings.get("switching"))
        names = table(settings).get("levels") or {}
        # 借用 serve 的對話辨識與「同一題沿用、對話內只往上」。這裡的模型是系列名。
        levels = {level: names.get(level) or level for level in LEVELS} if self.switching else {"low": "-"}
        self.router = serve.Router({**settings, "serve": dict(upstream=upstream, levels=levels, api_key_env=None)})

    def choose(self, body, model):
        """回傳 (這一題的索引鍵, level, 模型)。"""
        key, level, target, _ = self.router.decide(dict(messages=messages(body.get("contents"))))
        ladder = table(self.settings).get("ladder") or []
        if self.picked not in (None, model):
            # 使用者在畫面上改了模型，之後照他的。
            self.switching = False
        self.picked = model
        if not self.switching or Switch(table(self.settings)).rank(model) is None or target["model"] not in ladder:
            return key, level, model
        found = match(target["model"], self.available or [], table(self.settings).get("skip", []))
        return key, level, found or model


class Handler(serve.Handler):
    chooser: Chooser

    def _local(self):
        # 只服務我們開的那個畫面：它一定帶著同一把金鑰。
        key = os.environ["GEMINI_API_KEY"]
        return super()._local() and key in (self.headers.get("x-goog-api-key"),
                                            (self.headers.get("authorization") or "").removeprefix("Bearer "))

    def _models(self):
        """這把金鑰實際能用的模型，問一次就記住。"""
        self.chooser.available = []
        with self._open("/v1beta/models?pageSize=1000") as reply:
            if reply.code == 200:
                self.chooser.available = [m["name"].split("/")[-1] for m in json.loads(reply.read()).get("models", [])]

    def do_GET(self):
        if not self._local():
            return self._fail(403, "只接受本機連線")
        try:
            self._relay(self._open(self.path))
        except (OSError, ValueError) as error:
            self._fail(502, type(error).__name__)

    def do_POST(self):
        if not self._local():
            return self._fail(403, "只接受本機連線")
        try:
            data = self.rfile.read(int(self.headers.get("content-length") or 0))
            path, _, query = self.path.partition("?")
            call = _CALL.search(path)
            body = json.loads(data) if call else None
            # 沒有工具的是產生標題之類的背景小題，不動。
            if not call or not isinstance(body, dict) or not body.get("tools"):
                return self._relay(self._open(self.path, data))
            without_labels(body.get("contents"))
            key, level, model = self.chooser.choose(body, call[1])
            if self.chooser.switching and self.chooser.available is None:
                self._models()
                key, level, model = self.chooser.choose(body, call[1])
            path = path[:call.start(1)] + model + path[call.end(1):] + ("?" + query if query else "")
            for effort in serve.efforts(level):
                if (model, effort) in self.refused:
                    continue
                reply = self._open(path, json.dumps(with_level(body, effort)).encode())
                if reply.code != 400 or effort is None:
                    break
                with reply:
                    detail = reply.read()
                if b"thinking" not in detail.lower():
                    self.send_response(400)
                    self.send_header("content-type", "application/json")
                    self.end_headers()
                    return self.wfile.write(detail)
                self.refused.add((model, effort))
            if reply.code != 200 or self.chooser.marked == key:
                return self._relay(reply)
            budget = "thinkingBudget" in ((body.get("generationConfig") or {}).get("thinkingConfig") or {})
            shown = (model, model != call[1]) if self.chooser.switching else None
            self._stamped(reply, header(None if budget else NAMES.get(effort), shown,
                                        self.chooser.settings.get("language")), key)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (OSError, ValueError, KeyError) as error:
            self._fail(502, type(error).__name__ + "：" + str(error)[:200])

    def _stamped(self, reply, text, key):
        with reply:
            stream = "event-stream" in (reply.headers.get("content-type") or "")
            self.send_response(200)
            self.send_header("content-type", reply.headers.get("content-type") or "application/json")
            self.end_headers()
            for line in reply if stream else [reply.read()]:
                if text:
                    try:
                        marked = stamp(line, text)
                    except (ValueError, AttributeError, TypeError):
                        marked = None
                    if marked:
                        # 一題只標一次。先用工具再回答時，標在後面那段文字。
                        line, text, self.chooser.marked = marked, None, key
                self.wfile.write(line)
                self.wfile.flush()


def small(settings, upstream):
    """用同一把金鑰的小模型判斷難度。"""
    def ask(system, data, timeout):
        key = os.environ["GEMINI_API_KEY"]
        model = settings["classifier"].get("model")
        if not model:
            request = urllib.request.Request(upstream + "/v1beta/models?pageSize=1000",
                                             headers={"x-goog-api-key": key})
            with urllib.request.build_opener(serve._NoRedirect).open(request, timeout=timeout) as reply:
                names = [m["name"].split("/")[-1] for m in json.loads(reply.read()).get("models", [])]
            ladder = table(settings).get("ladder") or []
            model = next(filter(None, (match(name, names) for name in ladder)))
            settings["classifier"]["model"] = model
        body = dict(systemInstruction=dict(parts=[dict(text=system)]),
                    contents=[dict(role="user", parts=[dict(text=data)])],
                    generationConfig=dict(thinkingConfig=dict(thinkingLevel="LOW")))
        request = urllib.request.Request(f"{upstream}/v1beta/models/{model}:generateContent",
                                         data=json.dumps(body).encode(),
                                         headers={"x-goog-api-key": key, "content-type": "application/json"})
        with urllib.request.build_opener(serve._NoRedirect).open(request, timeout=timeout) as reply:
            parts = json.loads(reply.read())["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))

    return ask


def server(settings, upstream):
    if settings["classifier"].get("type") == "own":
        settings["classifier"] = {"timeout": 15, **settings["classifier"]}
        settings["classifier"]["ask"] = small(settings, upstream)
    chooser = Chooser(settings, upstream)
    handler = type("Bound", (Handler,), dict(router=chooser.router, chooser=chooser, refused=set()))
    return serve.ThreadingHTTPServer(("127.0.0.1", 0), handler)


def official(program, arguments, settings) -> int:
    upstream = os.environ.get("GOOGLE_GEMINI_BASE_URL", HOST).rstrip("/")
    with server(settings, upstream) as running:
        threading.Thread(target=running.serve_forever, daemon=True).start()
        env = {**os.environ, "GOOGLE_GEMINI_BASE_URL": f"http://127.0.0.1:{running.server_address[1]}"}
        # 只影響這一次，不改使用者存的設定。
        own = ["--settings", '{"modelProvider":"gemini"}'] if os.path.basename(program).startswith("agy") else []
        with subprocess.Popen([program, *own, *arguments], env=env) as screen:
            while True:
                try:
                    code = screen.wait()
                    break
                except KeyboardInterrupt:
                    continue
        running.shutdown()
    return code


# ---------- Google 帳號登入：ACP 聊天視窗 ----------

def clean(text) -> str:
    """去掉控制碼，避免內容偽裝成畫面或同意提示。"""
    return _CONTROL.sub("", str(text))


class Chat:
    """透過 agy acp 的一段對話。一次只做一件事，不需要執行緒。"""

    def __init__(self, child, settings, cwd, interactive=True):
        self.child, self.settings, self.cwd = child, settings, cwd
        self.interactive = interactive
        self.count = 0
        self.main = self.judge = None
        self.judged = 0
        self.caught = None
        self.wrote = False
        if settings["classifier"].get("type") == "own":
            settings["classifier"] = {"timeout": 20, **settings["classifier"], "ask": self.ask}

    def send(self, **message):
        self.child.stdin.write(json.dumps(dict(jsonrpc="2.0", **message), ensure_ascii=False).encode() + b"\n")
        self.child.stdin.flush()

    def call(self, method, **params):
        self.count += 1
        ident = self.count
        self.send(id=ident, method=method, params=params)
        while line := self.child.stdout.readline():
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if "method" in data:
                self.handle(data)
            elif data.get("id") == ident:
                if "error" in data:
                    raise RuntimeError(clean(data["error"].get("message", "未知錯誤")))
                return data.get("result") or {}
        raise RuntimeError("agy 已經結束")

    def handle(self, data):
        p = data.get("params") or {}
        if "id" in data:
            if data["method"] == "session/request_permission":
                self.send(id=data["id"], result=dict(outcome=self.permit(p)))
            else:
                self.send(id=data["id"], error=dict(code=-32601, message="not supported"))
            return
        update = p.get("update") or {}
        kind = update.get("sessionUpdate")
        text = (update.get("content") or {}).get("text") if kind == "agent_message_chunk" else None
        if p.get("sessionId") == self.judge:
            if text and self.caught is not None:
                self.caught.append(text)
        elif text:
            self.talk.heard(text, "")
            print(clean(text), end="", flush=True)
            self.wrote = True
        elif kind == "tool_call":
            print(("\n" if self.wrote else "") + "· " + clean(update.get("title") or "使用工具")[:200], flush=True)
            self.wrote = False

    def permit(self, p):
        """要不要讓它動手，一律問使用者。判斷難度的對話不准做任何事。"""
        cancelled = dict(outcome="cancelled")
        if p.get("sessionId") != self.main or not self.interactive:
            return cancelled
        tool = p.get("toolCall") or {}
        print("\n\nGemini 想要：" + clean(tool.get("title") or "使用工具"))
        if tool.get("rawInput"):
            print(clean(json.dumps(tool["rawInput"], ensure_ascii=False))[:2000])
        choices = p.get("options") or []
        for number, choice in enumerate(choices, 1):
            print(f"  {number}. {clean(choice.get('name'))}")
        try:
            answer = input("輸入號碼（直接按 Enter 是不同意）：").strip()
        except EOFError:
            return cancelled
        if answer.isdigit() and 1 <= int(answer) <= len(choices):
            return dict(outcome="selected", optionId=choices[int(answer) - 1]["optionId"])
        return cancelled

    def options(self, result):
        """記下目前的模型、等級與可選清單。"""
        found = {o.get("id"): o for o in result.get("configOptions") or []}
        if "model" in found:
            self.model = found["model"].get("currentValue")
            self.catalog = [v["value"] for v in found["model"].get("options") or []]
        level = found.get("thought_level") or {}
        self.level = level.get("currentValue")
        self.levels = [v["value"] for v in level.get("options") or []]

    def set(self, name, value):
        self.options(self.call("session/set_config_option", sessionId=self.main, configId=name, value=value))

    def start(self):
        self.model = self.level = None
        self.catalog, self.levels = [], []
        result = self.call("session/new", cwd=self.cwd, mcpServers=[])
        self.main = result["sessionId"]
        self.options(result)
        rows = table(self.settings)
        # Orchestrator 不能調等級，先換成一般模型。
        if any(word in (self.model or "") for word in rows.get("skip", [])):
            usual = match((rows.get("levels") or {}).get("medium"), self.catalog, rows["skip"])
            if usual:
                self.set("model", usual)
        self.talk = Session(self.settings)
        self.switch = Switch(rows if self.settings.get("switching") else None)

    def ask(self, system, data, timeout):
        """另開一段對話，用最輕的模型判斷難度。"""
        if not self.judge or self.judged >= 20:
            self.judge = None
            made = self.call("session/new", cwd=self.cwd, mcpServers=[])
            self.judge, self.judged = made["sessionId"], 0
            names = [v["value"] for o in made.get("configOptions") or [] if o.get("id") == "model"
                     for v in o.get("options") or []]
            ladder = table(self.settings).get("ladder") or []
            model = self.settings["classifier"].get("model") or next(
                filter(None, (match(name, names) for name in ladder)))
            for name, value in (("model", model), ("thought_level", "low")):
                self.call("session/set_config_option", sessionId=self.judge, configId=name, value=value)
        self.judged += 1
        self.caught = []
        stop = threading.Timer(timeout, lambda: self.send(method="session/cancel", params=dict(sessionId=self.judge)))
        stop.start()
        try:
            self.call("session/prompt", sessionId=self.judge, prompt=[dict(type="text", text=system + "\n\n" + data)])
            return "".join(self.caught)
        finally:
            stop.cancel()
            self.caught = None

    def adjust(self, question):
        """依這一題的難度設定模型與等級。"""
        verdict = self.talk.assess(question)
        if verdict.manual:
            self.switch.stop()
        if not verdict.level or verdict.manual:
            return
        want = self.switch.pick(verdict.level, verdict.reason, self.model, self.catalog)
        if want != self.model:
            self.set("model", want)
        chosen = nearest(verdict.level, self.levels)
        if chosen and chosen != self.level:
            self.set("thought_level", chosen)

    def say(self, question):
        try:
            self.adjust(question)
        except RuntimeError as error:
            print(f"（這題沒有調整：{error}）")
        # 顯示 agy 回報的實際設定，不是我們要求的值。
        changed = self.switch.base and self.model != self.switch.base
        line = header(NAMES.get(self.level), (self.model, changed), self.settings.get("language"))
        print(line.replace("*", "").strip(), flush=True)
        self.wrote = False
        try:
            self.call("session/prompt", sessionId=self.main, prompt=[dict(type="text", text=question)])
        except KeyboardInterrupt:
            self.send(method="session/cancel", params=dict(sessionId=self.main))
            print("\n（已中斷）", end="")
        print("\n")


def read_question():
    """讀一題。一次貼上多行時合成同一題。"""
    text = input("你：")
    if sys.platform != "win32":
        import select
        while select.select([sys.stdin], [], [], 0.05)[0]:
            line = sys.stdin.readline()
            if not line:
                break
            text += "\n" + line.rstrip("\n")
    return text.strip()


def chat(agy, arguments, settings) -> int:
    once = None
    if arguments:
        if arguments[0] not in ("-p", "--print", "--prompt") or len(arguments) < 2:
            print('用 Google 帳號登入時只支援：pmr gemini，或 pmr gemini -p "問題"', file=sys.stderr)
            return 2
        once = " ".join(arguments[1:])
    with subprocess.Popen([agy, "acp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          start_new_session=True) as child:
        talk = Chat(child, settings, os.getcwd(), interactive=once is None)
        try:
            talk.call("initialize", protocolVersion=1, clientCapabilities={},
                      clientInfo=dict(name="prompt-model-router", version=__version__))
            talk.start()
            if once is not None:
                talk.say(once)
                return 0
            try:
                import readline  # noqa: F401  讓輸入時可以用方向鍵修改
            except ImportError:
                pass
            print("Gemini 聊天。每題自動調推理等級。/new 開新對話，/exit 離開，Ctrl+C 中斷回答。\n")
            while True:
                try:
                    question = read_question()
                except (EOFError, KeyboardInterrupt):
                    print()
                    return 0
                if question in ("/exit", "/quit"):
                    return 0
                if question == "/new":
                    talk.start()
                    print("（已開新對話）\n")
                elif question:
                    talk.say(question)
        except (RuntimeError, OSError, KeyError) as error:
            print(f"Gemini 沒有接上：{error}\n請先執行 agy，確認已登入而且能聊天。", file=sys.stderr)
            return 1
        finally:
            child.terminate()


def run(arguments) -> int:
    settings = config.load_own()
    agy, gemini = shutil.which("agy"), shutil.which("gemini")
    if os.environ.get("GEMINI_API_KEY") and (agy or gemini):
        return official(agy or gemini, arguments, settings)
    if agy:
        return chat(agy, arguments, settings)
    if gemini:
        print("Gemini CLI 需要 GEMINI_API_KEY 才能逐題調整。用 Google 帳號登入請改裝 Antigravity CLI（agy）。",
              file=sys.stderr)
        return 1
    print("找不到 agy 或 gemini。請先安裝並登入官方的 Antigravity CLI。", file=sys.stderr)
    return 1
