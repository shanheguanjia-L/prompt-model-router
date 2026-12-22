"""Orca 的原生 Codex 協定。只改互動式使用者回合的兩個推理欄位。"""

import json
from pathlib import Path
from prompt_model_router import config
from prompt_model_router.codex import Turns
from .chat import content_text
from .scope import paused, LIMIT


class Router(Turns):
    def __init__(self, cwd, settings=None):
        super().__init__(settings or config.load())
        self.cwd = cwd
        self.orca = self.eligible = self.resumed = False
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
        if mode.get("mode") not in {"default", "plan"} or not isinstance(
            mode.get("settings"), dict
        ):
            return line
        if not self.rewrite(p, content_text(p["input"]), self.model, self.resumed):
            return line
        return (
            json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        )

    def reply(self, line):
        return self.label.forward(line, self.display_thread)
