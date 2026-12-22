"""依難度挑模型。哪些模型、各級用哪個，全部來自設定。

名稱用「系列」描述時，從代理當下回報的清單挑版本最新的正式版，不必跟著新版改設定。
"""
from __future__ import annotations

import re


def split(model: str):
    """回傳 (名稱中的詞, 版本)。日期尾碼與 [1m] 之類的標記不算版本。"""
    parts = re.split(r"[-_./:]+", (model or "").split("[")[0].lower())
    words = [p for p in parts if not p.isdigit()]
    return words, tuple(int(p) for p in parts if p.isdigit() and len(p) < 8)


def _family(model):
    # 只認「廠商-系列-版本」這類寫法。多一個詞的預覽版或變體不認。
    words, _ = split(model)
    return words[-1] if 1 <= len(words) <= 2 else None


def match(want: str, available, skip=()):
    """want 可以是完整代號或系列名。找不到回傳 None。"""
    # 清單常同時列別名與帶版本的代號，有版本的優先。
    found = [(split(m)[1], m) for m in available
             if split(m)[1] and _family(m) == want and not any(word in m for word in skip)]
    if found:
        return max(found)[1]
    return want if want in available else None


class Switch:
    """一段新對話的模型。

    第一題可換輕或換重，之後只往上，優先換回使用者原本選的。
    使用者自己改模型、用 [manual]、或換模型失敗，這段對話就不再自動換。接續的舊對話不換。
    """

    def __init__(self, table=None, resumed=False):
        self.table = table or {}
        self.stopped = resumed or not self.table
        self.base = self.now = None

    def stop(self):
        self.stopped = True

    def rank(self, model):
        ladder = self.table.get("ladder", [])
        if not model or any(word in model for word in self.table.get("skip", [])):
            return None
        plain = model.split("[")[0]
        name = plain if plain in ladder else _family(plain)
        return ladder.index(name) if name in ladder else None

    def pick(self, level, reason, current, available):
        """回傳這題該用的模型。不換就回傳原本該用的那個。"""
        if self.stopped:
            return current
        if self.rank(current) is None:
            self.stop()
            return current
        first = self.base is None
        if first:
            self.base = self.now = current
        if reason == "forced":
            return self.now
        name = self.table.get("levels", {}).get(level)
        ladder = self.table.get("ladder", [])
        if name not in ladder:
            return self.now
        want, here = ladder.index(name), self.rank(self.now)
        # 自己選了更輕的模型，最簡單的題目不必換重。
        if level == "low" and here < want:
            return self.now
        # 已經選了更強的模型又遇到最難的題目，尊重原本的選擇。
        if want == here or (want < here and (not first or level == "xhigh")):
            return self.now
        if not first and self.rank(self.base) >= want:
            goal = self.base
        else:
            goal = match(name, available, self.table.get("skip", []))
        if goal and (goal == self.base or goal in available):
            self.now = goal
        return self.now
