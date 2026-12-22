"""僅在傳給 Orca 的正式回答標記 Codex 回合設定，保留原始對話檔案。"""

import json
from pathlib import Path
import os
import re

import mmap


def session_file(home, thread):
    if not re.fullmatch(
        r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", thread
    ):
        raise ValueError("沒有對應的對話。")
    files = list((home / "sessions").glob(f"*/*/*/rollout-*-{thread}.jsonl"))
    if len(files) != 1:
        raise ValueError("找不到唯一對應的本機回合紀錄，無法確認。")
    return files[0]


def recorded_effort(home, thread, turn):
    """從最新一端查指定回合。無法核對時不借用上一題或送出值。"""
    if not isinstance(turn, str) or not turn:
        return None
    path = session_file(home, thread)
    with (
        path.open("rb") as stream,
        mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as buf,
    ):
        end = len(buf)
        while end:
            at = buf.rfind(b'"turn_context"', 0, end)
            if at < 0:
                break
            start = buf.rfind(b"\n", 0, at) + 1
            end = start
            if at - start > 180:
                continue
            stop = buf.find(b"\n", at)
            if stop < 0:
                stop = len(buf)
            if stop - start > 4 * 1024 * 1024:
                continue
            row = json.loads(buf[start:stop])
            if (
                row.get("type") == "turn_context"
                and row["payload"].get("turn_id") == turn
            ):
                return row["payload"].get("effort")
    return None


NAMES = {
    "none": "None",
    "minimal": "Minimal",
    "low": "Low",
    "medium": "Medium",
    "high": "High",
    "xhigh": "Extra High",
    "max": "Max",
    "ultra": "Ultra",
    "persistent": "Persistent",
}
EVENTS = (
    b'"item/started"',
    b'"item/completed"',
    b'"item/agentMessage/delta"',
    b'"turn/completed"',
)
_LEVELS = r"(?:None|Minimal|Low|Medium|High|Extra High|Max|Ultra|Persistent|未確認|unconfirmed)"
EXISTING = re.compile(
    r"^\*\*(?:推理等級｜|Reasoning effort: )" + _LEVELS + r"\*\*"
    r"(?:(?:　模型｜|  Model: )[^\n]{1,80})?\n\n"
)


def header(effort, model=None, language="zh-TW"):
    """model 是 (代號, 是否自動換過)。沒有開啟換模型時為 None。"""
    english = language == "en"
    line = (
        f"**Reasoning effort: {effort or 'unconfirmed'}**"
        if english
        else f"**推理等級｜{effort or '未確認'}**"
    )
    if model:
        name, changed = model
        line += (
            f"  Model: {name}" + (" (auto)" if changed else "")
            if english
            else f"　模型｜{name}" + ("（自動）" if changed else "")
        )
    return line + "\n\n"


class ReplyLabel:
    def __init__(self, home=None):
        self.home = home or Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        self.key = self.effort = None
        self.pending = set()
        self.language, self.model, self.heard = "zh-TW", None, None

    def label(self, thread, turn, text):
        if not self.effort:
            try:
                self.effort = NAMES.get(recorded_effort(self.home, thread, turn))
            except Exception:
                self.effort = None
        return header(self.effort, self.model, self.language) + EXISTING.sub(
            "", text, count=1
        )

    @staticmethod
    def answer(item):
        return (
            item.get("type") == "agentMessage"
            and item.get("phase") in (None, "final_answer")
            and not item.get("moderation")
        )

    def process(self, raw, thread):
        if not thread or not any(tag in raw[:220] for tag in EVENTS):
            return raw
        obj = json.loads(raw)
        method = obj.get("method")
        p = obj.get("params") or {}
        if p.get("threadId") != thread or "id" in obj:
            return raw
        turn = p.get("turnId") or (p.get("turn") or {}).get("id")
        if not turn:
            return raw
        key = thread, turn
        if self.key != key:
            self.key, self.effort = key, None
            self.pending.clear()
        if method == "item/agentMessage/delta":
            # 完整的 item 會覆蓋累加的 delta。只替第一個有內容的片段加標籤。
            if p.get("itemId") not in self.pending or not p.get("delta"):
                return raw
            self.pending.remove(p["itemId"])
            p["delta"] = self.label(thread, turn, p["delta"])
        elif method in ("item/started", "item/completed", "turn/completed"):
            items = (
                p["turn"].get("items", [])
                if method == "turn/completed"
                else [p["item"]]
            )
            changed = False
            for item in items:
                if not self.answer(item):
                    continue
                if method == "item/started" and not item.get("text"):
                    self.pending.add(item["id"])
                    continue
                self.pending.discard(item.get("id"))
                if item.get("text"):
                    if self.heard and method == "item/completed":
                        self.heard(thread, item["text"])
                    item["text"] = self.label(thread, turn, item["text"])
                    changed = True
            if not changed:
                return raw
        else:
            return raw
        return (
            json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        )

    def forward(self, raw, thread):
        try:
            return self.process(raw, thread)
        except Exception:
            return raw
