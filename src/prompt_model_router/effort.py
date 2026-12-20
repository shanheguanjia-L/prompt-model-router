"""離線預覽推理設定。決策結果不表示模型已經接受這個檔位。"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable

from .core import evaluate
from .text import normalize

LEVELS = ("low", "medium", "high", "xhigh")
_PREFIX = re.compile(r"^\[(low|medium|high|xhigh|manual|手動)\](?:\s+|$)", re.I)
_FOLLOW = re.compile(
    r"(?:好[啊的]?[, ]*)?(?:那就?)?(?:請你?)?(?:照做|照辦|執行|下一步|"
    r"繼續(?:做|吧|跑|下去|執行|處理|完成)?|接著做|做完|全部做|好[啊的]?|"
    r"ok|yes|go ahead|continue|keep going|do it|続けて|続き)[。.!！ ]*",
    re.I,
)


@dataclass(frozen=True)
class Effort:
    """target 是建議值，selected 是可送出的值。None 代表沿用宿主設定。"""

    target: str | None
    selected: str | None
    source: str
    limited: bool = False
    floor_applied: bool = False


def choose_effort(
    prompt: str, *, supported: Iterable[str] = LEVELS, previous: str | None = None
) -> Effort:
    """僅依當次提供的能力與同一對話的上一檔決策，不儲存輸入。"""
    if len(prompt) > 240000:
        return Effort(None, None, "skip")
    text = prompt.strip()
    if not text or text.startswith("/"):
        return Effort(None, None, "skip")
    if isinstance(supported, str):
        raise ValueError("supported 需為檔位清單")
    allowed = set(supported).intersection(LEVELS)
    match = _PREFIX.match(text)
    forced = match[1].lower() if match else None
    if forced in ("manual", "手動"):
        return Effort(None, None, "manual")
    if match:
        text = text[match.end() :].strip()
    floor = False
    if not forced and previous in LEVELS and _FOLLOW.fullmatch(normalize(text).strip()):
        target, source = previous, "previous"
    elif not text:
        target, source = forced, "explicit"
    else:
        result = evaluate(
            text, override_level=LEVELS.index(forced) + 1 if forced else None
        )
        target = LEVELS[int(result.level[1:]) - 1]
        source = "explicit" if forced else "auto"
        floor = "floor_override_rejected" in result.warnings
    # 可用的最高檔可能低於需求。保留這個差距，不虛報達到目標。
    candidates = LEVELS[: LEVELS.index(target) + 1]
    chosen = next((v for v in reversed(candidates) if v in allowed), None)
    return Effort(target, chosen, source, chosen != target, floor)
