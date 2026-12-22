"""Claude Code 與 Antigravity 的本機設定讀回及訊息標籤。"""

from prompt_model_router import config
from prompt_model_router.effort import LEVELS
from prompt_model_router.session import Session, nearest
from prompt_model_router.switching import Switch
from prompt_model_router.labels import EXISTING, NAMES, header
from .scope import paused

HEADER = "[End of prior conversation context. Respond to the user’s message below.]"


def content_text(value):
    if isinstance(value, str):
        text = value.strip()
    elif isinstance(value, list):
        parts = [
            b["text"]
            for b in value
            if isinstance(b, dict)
            and b.get("type") == "text"
            and isinstance(b.get("text"), str)
        ]
        text = "\n".join(parts).strip()
    else:
        return ""
    if text.startswith("[Conversation context carried over") and HEADER in text:
        text = text.rsplit(HEADER, 1)[1].strip()
    return text


class Choice:
    agent = None

    def __init__(self, settings=None, resumed=False):
        self.settings = settings or config.load()
        self.previous = self.baseline = self.current = None
        self.applied = False
        self.marked = False
        self.verdict = self.label = None
        self.reset(resumed)

    def reset(self, resumed=False):
        """開新對話或接續舊對話時呼叫。接續的對話不換模型。"""
        self.talk = Session(self.settings, resumed)
        table = self.settings["models"].get(self.agent)
        self.switch = Switch(table if self.settings.get("switching") else None, resumed)

    def choose(self, text, supported, current):
        self.current = None
        self.marked = False
        self.verdict = self.label = None
        if not self.applied:
            self.baseline = current
        if current not in NAMES or current not in supported:
            return None
        if not paused():
            self.verdict = self.talk.assess(text)
        return self.target(supported)

    def target(self, supported):
        verdict = self.verdict
        chosen = None
        if verdict and verdict.level and not verdict.manual:
            chosen = nearest(verdict.level, supported)
        if chosen:
            return chosen
        return self.baseline if self.applied and self.baseline in supported else None

    def route_model(self, model, available):
        """回傳這題該用的模型。不需要換就回傳原值。"""
        verdict = self.verdict
        if not verdict or not verdict.level:
            return model
        if verdict.manual:
            # [manual] 等於整段對話回到原本選的模型。
            back = self.switch.base if self.switch.base and not self.switch.stopped else model
            self.switch.stop()
            return back
        return self.switch.pick(verdict.level, verdict.reason, model, available)

    def note_model(self, actual):
        if actual and self.switch.base and not self.switch.stopped:
            self.label = actual, actual != self.switch.base

    def verified(self, level):
        self.current = level if level in NAMES else None
        if self.current in LEVELS:
            self.previous = self.current

    def stamp(self, text):
        return header(
            NAMES.get(self.current), self.label, self.settings.get("language")
        ) + EXISTING.sub("", text, count=1)


class Claude(Choice):
    agent = "claude"

    def __init__(self, rpc, settings=None, resumed=False):
        super().__init__(settings, resumed)
        self.rpc, self.models = rpc, {}
        self.initialized = self.busy = False
        self.pending = {}
        self.stream = self.stream_marked = None

    def incoming(self, msg):
        if msg.get("type") == "control_request":
            req = msg.get("request", {})
            cmd = req.get("subtype")
            if cmd == "initialize":
                self.pending[msg["request_id"]] = cmd
            if cmd == "set_model" or (
                cmd == "apply_flag_settings"
                and "effortLevel" in req.get("settings", {})
            ):
                self.applied = False
                if cmd == "set_model":
                    self.previous = None
                    # 使用者自己改了模型，這段對話不再自動換。
                    if self.switch.base:
                        self.switch.stop()
            return
        if (
            not self.initialized
            or self.busy
            or msg.get("type") != "user"
            or msg.get("parent_tool_use_id")
        ):
            return
        if msg.get("isSynthetic") or msg.get("isReplay"):
            return
        self.busy = True
        self.current = self.stream = self.stream_marked = None
        self.marked = False
        text = content_text(msg.get("message", {}).get("content"))
        settings = self.rpc("get_settings", {}).get("applied", {})
        current = settings.get("effort")
        model = settings.get("model", "").split("[")[0]
        allowed = self.models.get(model, [])
        target = self.choose(text, allowed, current)
        if settings.get("ultracode") or settings.get("ultracodeRequested"):
            return
        full = settings.get("model", "")
        want = self.route_model(full, self.models)
        if want != full:
            try:
                self.rpc("set_model", {"model": want})
            except Exception:
                self.switch.stop()
            settings = self.rpc("get_settings", {}).get("applied", {})
            current = settings.get("effort")
            model = settings.get("model", "").split("[")[0]
            if model != want.split("[")[0]:
                self.switch.stop()
            allowed = self.models.get(model, [])
            target = self.target(allowed)
        self.note_model(settings.get("model", ""))
        if target and target != current:
            self.applied = True
            self.rpc("apply_flag_settings", {"settings": {"effortLevel": target}})
            settings = self.rpc("get_settings", {}).get("applied", {})
            current = settings.get("effort")
        if current in allowed and settings.get("model", "").split("[")[0] == model:
            self.verified(current)

    def outgoing(self, msg):
        typ = msg.get("type")
        if typ == "control_response":
            r = msg.get("response", {})
            if (
                self.pending.pop(r.get("request_id"), None) == "initialize"
                and r.get("subtype") == "success"
            ):
                self.initialized = True
                for model in (r.get("response") or {}).get("models", []):
                    for k in ("value", "resolvedModel"):
                        if model.get(k) and (
                            "supportedEffortLevels" in model
                            or model.get("supportsEffort") is False
                        ):
                            self.models[model[k]] = (
                                model.get("supportedEffortLevels") or []
                            )
            return False
        if not self.busy or msg.get("parent_tool_use_id"):
            return False
        if typ == "stream_event":
            ev = msg.get("event", {})
            if ev.get("type") == "message_start":
                self.stream = ev.get("message", {}).get("id")
                self.stream_marked = None
            if (
                not self.marked
                and ev.get("type") == "content_block_delta"
                and ev.get("delta", {}).get("type") == "text_delta"
            ):
                d = ev["delta"]
                if d.get("text"):
                    d["text"] = self.stamp(d["text"])
                    self.stream_marked = self.stream
                    self.marked = True
                    return True
        if typ == "assistant":
            m = msg.get("message", {})
            mid = m.get("id")
            if any(b.get("type") == "tool_use" for b in m.get("content", [])):
                self.marked = False
                self.stream_marked = None
                return False
            if self.marked and (not mid or mid != self.stream_marked):
                return False
            for b in m.get("content", []):
                if b.get("type") == "text" and b.get("text"):
                    self.talk.heard(b["text"])
                    b["text"] = self.stamp(b["text"])
                    self.stream_marked = None
                    self.marked = True
                    return True
        if typ == "result":
            self.busy = False
            if (
                not self.marked
                and not msg.get("is_error")
                and msg.get("result")
                and isinstance(msg["result"], str)
            ):
                msg["result"] = self.stamp(msg["result"])
                return True
        return False


class Antigravity(Choice):
    """Orca 透過 Antigravity 啟動的 Gemini 及 Claude，依當下選單決定檔位。"""

    agent = "antigravity"

    def __init__(self, rpc, in_scope, settings=None):
        super().__init__(settings)
        self.rpc, self.in_scope = rpc, in_scope
        self.pending = {}
        self.session = self.active = self.model = self.level = None
        self.levels = []
        self.catalog = []
        self.uncertain = False

    def options(self, opts, manual=False):
        opts = {v.get("id"): v for v in opts if isinstance(v, dict)}
        self.model = opts.get("model", {}).get("currentValue", self.model)
        if "model" in opts:
            self.catalog = [
                v.get("value")
                for v in opts["model"].get("options", [])
                if isinstance(v, dict) and v.get("value")
            ]
        level = opts.get("thought_level", {})
        self.level = level.get("currentValue")
        self.levels = [v.get("value") for v in level.get("options", [])]
        self.uncertain = False
        if manual:
            self.applied = False

    def incoming(self, msg):
        method = msg.get("method")
        p = msg.get("params", {})
        if method in ("session/new", "session/load", "session/resume", "session/fork"):
            self.pending.clear()
            self.session = None
            self.active = self.model = self.level = self.previous = None
            self.applied = False
            self.reset(method != "session/new")
            if p.get("cwd") and self.in_scope(p["cwd"]):
                self.pending[msg["id"]] = (method, p.get("sessionId"))
            return
        if not self.session or p.get("sessionId") != self.session:
            return
        if method in ("session/set_config_option", "session/set_model"):
            self.pending[msg["id"]] = (method, p.get("configId", "model"))
            if self.switch.base and p.get("configId", "model") == "model":
                self.switch.stop()
            return
        if method != "session/prompt" or self.active is not None:
            return
        if self.model and not self.model.startswith(("gemini-", "claude-")):
            return
        self.active = msg["id"]
        self.marked = False
        self.current = None
        if not self.model or "orchestrator" in self.model:
            return
        target = self.choose(content_text(p.get("prompt")), self.levels, self.level)
        want = self.route_model(self.model, self.catalog)
        if want != self.model:
            try:
                self.options(
                    self.rpc(
                        "session/set_config_option",
                        {"sessionId": self.session, "configId": "model", "value": want},
                    )["configOptions"]
                )
            except Exception:
                self.switch.stop()
            if self.model != want:
                self.switch.stop()
            target = self.target(self.levels)
        self.note_model(self.model)
        if target and (target != self.level or self.uncertain):
            self.applied = True
            self.uncertain = True
            result = self.rpc(
                "session/set_config_option",
                {
                    "sessionId": self.session,
                    "configId": "thought_level",
                    "value": target,
                },
            )
            self.options(result["configOptions"])
        if not self.uncertain and self.level in self.levels:
            self.verified(self.level)

    def outgoing(self, msg):
        if "method" not in msg and "id" in msg:
            pair = self.pending.pop(msg["id"], None)
            if pair and "result" in msg:
                cmd, arg = pair
                r = msg["result"]
                if cmd in (
                    "session/new",
                    "session/load",
                    "session/resume",
                    "session/fork",
                ):
                    self.session = r.get("sessionId") or arg
                self.options(
                    r.get("configOptions", []), arg in ("model", "thought_level")
                )
            if msg["id"] == self.active:
                self.active = None
            return False
        if msg.get("method") != "session/update" or not self.session:
            return False
        p = msg.get("params", {})
        if p.get("sessionId") != self.session:
            return False
        update = p.get("update", {})
        event = update.get("sessionUpdate")
        if event == "config_option_update" and "configOptions" in update:
            self.options(update["configOptions"])
        if event == "tool_call" and self.active is not None:
            self.marked = False
        if (
            event == "agent_message_chunk"
            and self.active is not None
            and not self.marked
        ):
            content = update.get("content", {})
            if content.get("type") == "text" and content.get("text"):
                self.talk.heard(content["text"], "")
                content["text"] = self.stamp(content["text"])
                self.marked = True
                return True
        if event == "agent_message_chunk" and self.active is not None:
            content = update.get("content", {})
            if content.get("type") == "text" and content.get("text"):
                self.talk.heard(content["text"], "")
        return False
