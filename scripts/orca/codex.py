"""Orca 的原生 Codex 協定。只改互動式使用者回合的兩個推理欄位。"""

import json
import os
from pathlib import Path
from prompt_model_router import config
from prompt_model_router.effort import LEVELS
from prompt_model_router.session import Session, nearest
from prompt_model_router.switching import Switch
from .chat import content_text
from .labels import ReplyLabel
from .scope import paused, LIMIT


def supported(model):
    try:
        cache = (
            Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
            / "models_cache.json"
        )
        rows = json.loads(cache.read_bytes())["models"]
        matches = [
            m
            for m in rows
            if (m["slug"] == model if model else m.get("visibility") == "list")
        ]
        choices = [
            {v["effort"] for v in m["supported_reasoning_levels"]} for m in matches
        ]
        return set.intersection(*choices) if choices else set()
    except Exception:
        return set()


def models():
    """Codex 目前列出的模型，供自動換模型挑版本。"""
    cache = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    rows = json.loads((cache / "models_cache.json").read_bytes())["models"]
    return [m["slug"] for m in rows if m.get("visibility") == "list"]


class Router:
    def __init__(self, cwd, settings=None):
        self.cwd = cwd
        self.settings = settings or config.load()
        self.label = ReplyLabel()
        self.label.language = self.settings.get("language")
        self.label.heard = self.heard
        self.orca = self.eligible = self.resumed = False
        self.talks, self.switches = {}, {}
        self.model = None
        self.display_thread = None

    def heard(self, thread, text):
        if thread in self.talks:
            self.talks[thread].heard(text)

    def switch_model(self, thread, verdict, model):
        """Orca 每題都送選單上的模型，所以逐題改成這段對話正在用的。"""
        if thread not in self.switches:
            table = self.settings["models"].get("codex")
            self.switches[thread] = Switch(
                table if self.settings.get("switching") else None, self.resumed
            )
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

    def process(self, line):
        # 非目標訊息逐位元組轉交。
        if len(line) > LIMIT or not any(
            tag in line
            for tag in (
                b'"initialize"',
                b'"thread/start"',
                b'"thread/resume"',
                b'"thread/fork"',
                b'"turn/start"',
            )
        ):
            return line
        data = json.loads(line)
        method = data.get("method")
        p = data.get("params") or {}
        if method == "initialize":
            self.display_thread = None
            self.orca = p.get("clientInfo", {}).get("name") == "orca_desktop"
            self.eligible = False
        if not self.orca:
            return line
        if method in {"thread/start", "thread/resume", "thread/fork"}:
            self.resumed = method != "thread/start"
            self.display_thread = None
            self.eligible = False
            folder = p.get("cwd")
            self.model = p.get("model")
            self.eligible = bool(
                folder
                and Path(folder).resolve() == self.cwd
                and not p.get("ephemeral")
                and p.get("threadSource", "user") == "user"
            )
            return line
        if method != "turn/start" or not self.eligible:
            return line
        self.display_thread = None
        if not p.get("clientUserMessageId") or not p.get("threadId"):
            return line
        if p.get("cwd") and Path(p["cwd"]).resolve() != self.cwd:
            return line
        if p.get("outputSchema") is not None:
            return line
        self.display_thread = p["threadId"]
        self.label.model = None
        if paused():
            return line
        mode = p.get("collaborationMode") or {}
        settings = mode.get("settings")
        if mode.get("mode") not in {"default", "plan"} or not isinstance(
            settings, dict
        ):
            return line
        model = settings.get("model") or p.get("model") or self.model
        allowed = supported(model)
        if not allowed:
            return line
        if any(
            v not in (*LEVELS, "max", None)
            for v in (p.get("effort"), settings.get("reasoning_effort"))
        ):
            return line
        text = content_text(p["input"])
        thread = p["threadId"]
        talk = self.talks.get(thread)
        if talk is None:
            talk = self.talks[thread] = Session(self.settings, self.resumed)
        verdict = talk.assess(text)
        if not verdict.level:
            return line
        want = self.switch_model(thread, verdict, model)
        if verdict.manual:
            initial = settings.get("reasoning_effort") or p.get("effort")
            if initial in LEVELS:
                talk.anchor = initial
            return line
        if want != model:
            settings["model"] = want
            if p.get("model"):
                p["model"] = want
            allowed = supported(want)
        chosen = nearest(verdict.level, allowed)
        if chosen is None:
            return line
        p["effort"] = settings["reasoning_effort"] = chosen
        return (
            json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        )

    def reply(self, line):
        return self.label.forward(line, self.display_thread)
