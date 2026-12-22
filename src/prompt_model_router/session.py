"""同一段對話的難度判斷。前文只留在記憶體，由呼叫端決定是否保存 state()。"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .classifier import LEVELS, classify
from .core import evaluate
from .effort import _FOLLOW, _PREFIX, choose_effort
from .text import normalize

REFERS = re.compile(r"^(?:那就?|再|又|還是|也|順便|好|對|可以|選|就?照|按你|第?[一二三四1-9](?:[個項、, ]|$))|"
                    r"那個|這個|它|剛剛|剛才|上一|上面|前面|你說的|同樣|一樣|"
                    r"^(?:then|also|and|ok|yes)\b|\b(?:it|that|this|above|again)\b", re.I)
FAILED = re.compile(r"還是(?:不行|不對|不能|沒|一樣|錯|失敗|壞|會)|又(?:壞|錯|失敗|出錯|不行)|沒(?:有)?(?:用|效|修好|成功|解決)|"
                    r"仍然|依然|\bstill\b.{0,20}(?:fail|broken|wrong|error)|(?:doesn't|didn't|not) work", re.I)
STUCK = re.compile(r"測試(?:仍|還是)?失敗|沒有成功|還沒修好|修不好|無法重現|找不到原因|未通過|"
                   r"still fail|could not reproduce|couldn't reproduce|not (?:yet )?fixed", re.I)
NEW = re.compile(r"^(?:換個|換一個|另一件事|另外一件|新任務|新題目|new task|different question)", re.I)


@dataclass
class Verdict:
    """level 為 None 代表這則訊息不處理。reason 是代號，不含原文。"""

    level: str | None
    reason: str = "prompt"
    manual: bool = False


class Session:
    """anchor 是進行中任務的難度。classifier 預設依設定呼叫，未設定時只用規則。"""

    def __init__(self, settings=None, resumed=False):
        settings = settings or {}
        self.classifier = settings.get("classifier") or {}
        self.context = settings.get("context", True)
        self.anchor = None
        self.turns = int(resumed)
        self.reply = ""
        self.asks = []

    def heard(self, text, sep="\n"):
        self.reply = (self.reply + sep + text)[-4000:]

    def state(self):
        """可序列化。含最近三則提示詞，保存與否由呼叫端負責。"""
        return dict(anchor=self.anchor, turns=self.turns, asks=list(self.asks))

    def restore(self, state):
        anchor = state.get("anchor")
        self.anchor = anchor if anchor in LEVELS else None
        self.turns = max(0, int(state.get("turns") or 0))
        self.asks = [a for a in state.get("asks") or [] if isinstance(a, str)][-3:]

    def assess(self, prompt: str) -> Verdict:
        text = prompt.strip()
        if not text or text.startswith("/") or len(text) > 240000:
            return Verdict(None, "skip")
        match = _PREFIX.match(text)
        word = match[1].lower() if match else None
        manual = word in ("manual", "手動")
        forced = None if manual else word
        if match:
            text = text[match.end():].strip()
        verdict = self._judge(text, forced) if text else Verdict(forced, "forced" if forced else "skip")
        verdict.manual = manual
        return verdict

    def _judge(self, text, forced):
        rank = LEVELS.index
        new = bool(NEW.search(text))
        fresh = self.turns == 0 or new
        previous = None if fresh else self.anchor
        base = choose_effort(text, previous=previous).target or "medium"
        level, reason, refers, failed = base, "prompt", False, False
        if self.context and previous:
            simple = evaluate(text).intent in {"translate", "summarize"}
            short = len(text) <= 160 and not simple
            failed = short and bool(FAILED.search(text))
            refers = short and bool(failed or REFERS.search(text))
            if refers and rank(previous) > rank(level):
                level, reason = previous, "carried"
            if refers and STUCK.search(self.reply) and rank(level) < 2:
                level, reason = "high", "unfinished"
            if failed:
                level, reason = LEVELS[min(3, max(rank(level), rank(previous)) + 1)], "failed"
        if forced:
            level, reason = forced, "forced"
        else:
            follow = bool(_FOLLOW.fullmatch(normalize(text).strip()))
            guess = None
            # 沒有前文的「繼續」連模型也無從判斷。
            if not (follow and not self.asks):
                guess = classify(text, self.classifier, () if new else self.asks, "" if fresh else self.reply,
                                 not fresh and not self.asks)
            if guess:
                # 風險、失敗重試與承接是保底，其他關鍵字判斷讓位給分級器。
                floor = "low"
                if evaluate(text).floor_reasons or base == "xhigh" or (follow and previous):
                    floor = base
                if failed or reason == "unfinished":
                    floor = LEVELS[max(rank(floor), rank(level))]
                level = LEVELS[max(rank(guess), rank(floor))]
                refers = False
                if reason == "carried":
                    reason = "prompt"
        # 穿插的簡單問題不洗掉進行中任務的難度。
        if fresh or not self.anchor or refers or rank(level) >= 1:
            self.anchor = level
        self.turns += 1
        self.reply = ""
        self.asks = [*([] if new else self.asks), text[:6000]][-3:]
        return Verdict(level, reason)


def nearest(level, supported):
    """不高於目標的最高可用檔位。"""
    return next((x for x in reversed(LEVELS[:LEVELS.index(level) + 1]) if x in supported), None)
