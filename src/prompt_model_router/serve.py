"""本機轉接服務：工具把 API 網址指到這裡、模型填 auto，就逐題挑模型與推理等級。

支援 chat completions、responses、messages 三種格式。只聽本機位址，不寫入提示詞。
模型名稱不是設定的虛擬名稱時，請求原樣轉送。
"""
from __future__ import annotations

from collections import OrderedDict
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import sys
import threading
import urllib.error
import urllib.request

from .classifier import LEVELS, _NoRedirect
from .session import Session

DEFAULTS = dict(port=8790, model="auto", upstream="https://api.openai.com/v1", api_key_env=None,
                levels={}, effort=True, timeout=600)
PATHS = {"/chat/completions": "chat", "/responses": "responses", "/messages": "messages"}
_INJECTED = re.compile(r"<(system-reminder|environment_context|environment_details|user_instructions|session_context"
                       r"|hook_context)\b[^>]*>.*?</\1>", re.S)
# 有些工具把使用者打的字另外包起來，有這個標籤就只看裡面。
_TYPED = re.compile(r"<(?:user_query|USER_REQUEST)>(.*?)</(?:user_query|USER_REQUEST)>", re.S)
_RESPONSE_ID = re.compile(rb'"id"\s*:\s*"(resp_[A-Za-z0-9_-]+)"')
_DROP = {"host", "content-length", "connection", "accept-encoding", "origin", "referer", "transfer-encoding"}


# 轉給別家服務時只帶這些標頭，工具自己的金鑰與 cookie 一律不帶。
_SAFE = {"content-type", "accept", "user-agent", "anthropic-version", "anthropic-beta", "openai-beta"}


def _url(value) -> str:
    value = str(value).rstrip("/")
    if not value.startswith(("https://", "http://")):
        raise ValueError("upstream 需為 http 或 https")
    return value


def _target(spec, opt: dict) -> dict:
    """一個級別的目的地。字串代表預設服務上的模型；物件可另指定 upstream 與 api_key_env。"""
    spec = dict(model=spec) if isinstance(spec, str) else spec
    if not isinstance(spec, dict) or not isinstance(spec.get("model"), str) or not spec["model"]:
        raise ValueError("serve.levels 的每一級需為模型名稱，或含 model 的物件")
    unknown = set(spec) - {"model", "upstream", "api_key_env"}
    if unknown:
        raise ValueError("serve.levels 有不認得的欄位：" + "、".join(sorted(unknown)))
    own = "upstream" in spec and _url(spec["upstream"]) != opt["upstream"]
    env = spec.get("api_key_env", None if own else opt["api_key_env"])
    if env and env not in os.environ:
        raise ValueError(f"環境變數 {env} 沒有設定")
    return dict(model=spec["model"], upstream=_url(spec.get("upstream", opt["upstream"])), api_key_env=env, own=own)


def options(settings: dict) -> dict:
    value = {**DEFAULTS, **settings.get("serve", {})}
    value["upstream"] = _url(value["upstream"])
    named = [value["levels"].get(level) for level in LEVELS]
    first = next((spec for spec in named if spec), None)
    if not first:
        raise ValueError('請在設定檔填 serve.levels，例如 {"low": "小模型", "high": "大模型"}')
    levels = {}
    for level, spec in zip(LEVELS, named):
        first = spec or first
        levels[level] = _target(first, value)
    value["levels"] = levels
    return value


def _text(content) -> str:
    if isinstance(content, str):
        parts = [content]
    else:
        parts = [b.get("text", "") for b in content or []
                 if isinstance(b, dict) and b.get("type") in ("text", "input_text", "output_text")]
    text = _INJECTED.sub("", "\n".join(parts))
    typed = _TYPED.findall(text)
    return "\n".join(typed or [text]).strip()


def conversation(body: dict):
    """回傳 (使用者打過的每則文字, 最後一則助理回覆)。工具結果不算使用者訊息。"""
    items = body.get("messages", body.get("input"))
    if isinstance(items, str):
        items = [dict(role="user", content=items)]
    asks, reply = [], ""
    for item in items or []:
        if not isinstance(item, dict):
            continue
        text = _text(item.get("content"))
        if text and item.get("role") == "user":
            asks.append(text)
        elif text and item.get("role") == "assistant":
            reply = text
    return asks, reply


def _key(asks) -> str:
    return hashlib.sha256(json.dumps(asks).encode()).hexdigest()


class Router:
    """決定存在記憶體。同一題的多次請求沿用；同一段對話模型只往上。"""

    def __init__(self, settings: dict, size: int = 500):
        self.settings = settings
        self.options = options(settings)
        # 強弱順序：由 Low 到 Extra High 出現的不同目的地。
        self.ladder = []
        for target in self.options["levels"].values():
            if target not in self.ladder:
                self.ladder.append(target)
        self.seen = OrderedDict()
        self.responses = OrderedDict()
        self.size = size
        # 最近一題的結果，給 pmr check 用。不含提示詞。
        self.last = None
        self.lock = threading.Lock()

    def _put(self, table, key, value):
        with self.lock:
            table[key] = value
            table.move_to_end(key)
            while len(table) > self.size:
                table.popitem(last=False)

    def decide(self, body: dict):
        """回傳 (索引鍵, level, target, 這段對話是否換過服務)。"""
        asks, reply = conversation(body)
        linked = self.responses.get(body.get("previous_response_id"))
        if not asks:
            prior = self.seen.get(linked)
            return (linked, *prior[1:]) if prior else (None, "medium", self.options["levels"]["medium"], False)
        # 只帶新訊息的接續請求，前文靠上一個回應編號找回。
        key = _key([linked, *asks]) if linked else _key(asks)
        if key in self.seen:
            return (key, *self.seen[key][1:])
        prior = self.seen.get(linked or _key(asks[:-1]))
        talk = Session(self.settings, resumed=len(asks) > 1)
        if prior:
            talk.restore(prior[0])
        talk.heard(reply)
        level = talk.assess(asks[-1]).level or (prior[1] if prior else "medium")
        target = self.options["levels"][level]
        moved = False
        if prior:
            before, moved = prior[2], prior[3]
            if self.ladder.index(before) > self.ladder.index(target):
                target = before
            # 回應編號只有發出它的服務認得，接續請求不能換服務。
            if body.get("previous_response_id") and target["upstream"] != before["upstream"]:
                target = before
            moved = moved or target["upstream"] != before["upstream"]
        self._put(self.seen, key, (talk.state(), level, target, moved))
        return key, level, target, moved

    def remember(self, response_id: str, key):
        if key:
            self._put(self.responses, response_id, key)


def without_old_thinking(body: dict) -> dict:
    """換過服務的對話，拿掉前幾題的思考區塊：那是別家簽發的，新服務不收。本題的保留。"""
    field = "messages" if "messages" in body else "input"
    items = body.get(field)
    if not isinstance(items, list):
        return body
    last = max((n for n, item in enumerate(items)
                if isinstance(item, dict) and item.get("role") == "user" and _text(item.get("content"))), default=0)
    kept = []
    for n, item in enumerate(items):
        if n < last and isinstance(item, dict):
            if item.get("type") == "reasoning":
                continue
            if isinstance(item.get("content"), list):
                content = [b for b in item["content"]
                           if not (isinstance(b, dict) and b.get("type") in ("thinking", "redacted_thinking"))]
                if not content:
                    continue
                item = {**item, "content": content}
        kept.append(item)
    return {**body, field: kept}


def with_effort(kind: str, body: dict, level) -> dict:
    """設定推理等級。level 為 None 時連工具自己帶的也拿掉。"""
    fields = dict(chat=["reasoning"], responses=["reasoning"], messages=["output_config"])[kind]
    result = {k: v for k, v in body.items() if not (kind == "chat" and k == "reasoning_effort")}
    for field in fields:
        value = result.get(field)
        # chat 格式只有工具本來就帶 reasoning.effort 時才動它。
        if kind == "chat" and not (isinstance(value, dict) and "effort" in value):
            continue
        value = {k: v for k, v in (value or {}).items() if k != "effort"}
        if level is not None:
            value["effort"] = level
        if value:
            result[field] = value
        else:
            result.pop(field, None)
    if kind != "chat" and level is not None:
        result[fields[0]] = {**(result.get(fields[0]) or {}), "effort": level}
    if kind == "chat" and level is not None:
        result["reasoning_effort"] = level
    return result


def efforts(level):
    """上游不收較高的等級時依序退讓，最後不帶這個欄位。"""
    return [level, *(["high"] if level == "xhigh" else []), None]


class Handler(BaseHTTPRequestHandler):
    router: Router
    refused: set

    def log_message(self, *args):
        pass

    def _fail(self, code, message):
        data = json.dumps(dict(error=dict(message="pmr serve: " + message))).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _local(self) -> bool:
        # 擋掉網頁透過其他網域名稱打進本機服務。
        port = self.server.server_address[1]
        return self.headers.get("host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _open(self, path, data=None, target=None):
        opt = self.router.options
        target = target or dict(upstream=opt["upstream"], api_key_env=opt["api_key_env"], own=False)
        upstream = target["upstream"]
        if upstream.endswith("/v1") and path.startswith("/v1/"):
            path = path[3:]
        headers = {k: v for k, v in self.headers.items() if k.lower() not in _DROP}
        if target["own"]:
            headers = {k: v for k, v in headers.items() if k.lower() in _SAFE}
        if target["api_key_env"]:
            headers = {k: v for k, v in headers.items() if k.lower() not in ("authorization", "x-api-key")}
            key = os.environ[target["api_key_env"]]
            if path.split("?")[0].startswith("/messages"):
                headers["x-api-key"] = key
            else:
                headers["authorization"] = "Bearer " + key
        request = urllib.request.Request(upstream + path, data=data, headers=headers)
        try:
            return urllib.request.build_opener(_NoRedirect).open(request, timeout=opt["timeout"])
        except urllib.error.HTTPError as error:
            return error

    def _relay(self, reply, key=None):
        with reply:
            self.send_response(reply.code)
            for name, value in reply.headers.items():
                if name.lower() not in ("content-length", "connection", "transfer-encoding", "server", "date"):
                    self.send_header(name, value)
            self.end_headers()
            head = b""
            while chunk := reply.read1(65536):
                self.wfile.write(chunk)
                self.wfile.flush()
                if key and len(head) < 65536:
                    head += chunk
                    if found := _RESPONSE_ID.search(head):
                        self.router.remember(found[1].decode(), key)
                        key = None

    def do_GET(self):
        if not self._local():
            return self._fail(403, "只接受本機連線")
        path = self.path.split("?")[0].rstrip("/")
        opt = self.router.options
        found = None
        if path in ("/v1/models", "/models"):
            found = dict(object="list", data=[dict(id=opt["model"], object="model", owned_by="pmr")])
        elif path == "/v1/pmr-status":
            found = dict(levels={k: t["model"] for k, t in opt["levels"].items()}, last=self.router.last)
        if found:
            data = json.dumps(found).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        self._fail(404, "沒有這個路徑")

    def do_POST(self):
        if not self._local():
            return self._fail(403, "只接受本機連線")
        if not (self.headers.get("content-type") or "").startswith("application/json"):
            return self._fail(415, "只接受 application/json")
        try:
            data = self.rfile.read(int(self.headers.get("content-length") or 0))
            path = self.path.split("?")[0].rstrip("/")
            if path == "/v1/pmr-stop":
                self._fail(200, "結束")
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            kind = next((k for suffix, k in PATHS.items() if path.endswith(suffix)), None)
            body = json.loads(data) if data else {}
            opt = self.router.options
            # 數 token 之類的附屬請求帶虛擬名稱時，也要換成真的模型。
            if not isinstance(body, dict) or body.get("model") != opt["model"]:
                return self._relay(self._open(self.path, data))
            if not kind:
                target = opt["levels"]["medium"]
                body["model"] = target["model"]
                return self._relay(self._open(self.path, json.dumps(body).encode(), target))
            key, level, target, moved = self.router.decide(body)
            if moved:
                body = without_old_thinking(body)
            model = body["model"] = target["model"]
            for effort in efforts(level) if opt["effort"] else [None]:
                if (target["upstream"], model, effort) in self.refused:
                    continue
                sent = with_effort(kind, body, effort) if opt["effort"] else body
                reply = self._open(self.path, json.dumps(sent).encode(), target)
                if reply.code != 400 or effort is None:
                    break
                with reply:
                    detail = reply.read()
                if b"effort" not in detail.lower() and b"reasoning" not in detail.lower() \
                        and b"output_config" not in detail:
                    self.router.last = dict(level=level, model=model, effort=effort, code=400)
                    self.send_response(400)
                    self.send_header("content-type", "application/json")
                    self.end_headers()
                    return self.wfile.write(detail)
                self.refused.add((target["upstream"], model, effort))
            self.router.last = dict(level=level, model=model, effort=effort, code=reply.code)
            print(f"pmr serve: {level} -> {model}" + (f" ({effort})" if effort else ""), file=sys.stderr, flush=True)
            self._relay(reply, key if kind == "responses" else None)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (OSError, ValueError, KeyError) as error:
            self.router.last = dict(level=None, model=None, effort=None, code=502)
            self._fail(502, type(error).__name__ + "：" + str(error)[:200])


def server(settings: dict, port=None) -> ThreadingHTTPServer:
    router = Router(settings)
    handler = type("Bound", (Handler,), dict(router=router, refused=set()))
    return ThreadingHTTPServer(("127.0.0.1", router.options["port"] if port is None else port), handler)


def run(settings: dict, port=None) -> int:
    with server(settings, port) as running:
        opt = running.RequestHandlerClass.router.options
        print(f"pmr serve: http://127.0.0.1:{running.server_address[1]}/v1  模型名稱 {opt['model']}",
              file=sys.stderr, flush=True)
        for level, target in opt["levels"].items():
            print(f"  {level}: {target['model']} @ {target['upstream']}", file=sys.stderr, flush=True)
        try:
            running.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
