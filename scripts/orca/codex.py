"""Orca 的原生 Codex 協定。只改互動式使用者回合的兩個推理欄位。"""

import json
import os
from pathlib import Path
from prompt_model_router.effort import LEVELS, choose_effort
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


class Router:
    def __init__(self, cwd):
        self.cwd = cwd
        self.label = ReplyLabel()
        self.orca = self.eligible = False
        self.previous = {}
        self.model = None
        self.display_thread = None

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
        choice = choose_effort(
            text, previous=self.previous.get(thread), supported=allowed
        )
        if choice.selected is None:
            initial = settings.get("reasoning_effort") or p.get("effort")
            if choice.source == "manual" and initial in LEVELS:
                self.previous[thread] = initial
            return line
        p["effort"] = settings["reasoning_effort"] = choice.selected
        self.previous[thread] = choice.selected
        return (
            json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        )

    def reply(self, line):
        return self.label.forward(line, self.display_thread)
