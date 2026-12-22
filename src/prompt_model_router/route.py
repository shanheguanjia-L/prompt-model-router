"""給任何宿主用的通用介面：進一個 JSON，出這題的難度、推理檔位與建議模型。

本身不儲存任何內容。多輪對話請把回傳的 state 原樣帶回下一次。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json

from .classifier import LEVELS
from .session import Session, nearest
from .switching import Switch


def route(request: dict, settings: dict) -> dict:
    prompt = request.get("prompt")
    if not isinstance(prompt, str):
        raise ValueError("需要字串欄位 prompt")
    state = request.get("state") or {}
    talk = Session(settings)
    talk.restore(state)
    if isinstance(request.get("reply"), str):
        talk.heard(request["reply"])
    verdict = talk.assess(prompt)

    available = request.get("available_models") or []
    current = request.get("current_model")
    table = settings["models"].get(request.get("agent"))
    switch = Switch(table if settings.get("switching") else None)
    saved = state.get("switch") or {}
    switch.base, switch.now = saved.get("base"), saved.get("now")
    switch.stopped = switch.stopped or bool(saved.get("stopped"))
    # 使用者自己改了模型，就不再自動換。
    if switch.base and current not in (switch.base, switch.now):
        switch.stop()
    if verdict.manual:
        current = switch.base or current
        switch.stop()
    model = current
    if current and verdict.level and not verdict.manual:
        model = switch.pick(verdict.level, verdict.reason, current, available)

    supported = request.get("supported")
    if supported is None:
        supported = available.get(model, LEVELS) if isinstance(available, dict) else LEVELS
    effort = None
    if verdict.level and not verdict.manual:
        effort = nearest(verdict.level, supported)
    return dict(level=verdict.level, effort=effort, model=model, reason=verdict.reason, manual=verdict.manual,
                state=dict(talk.state(), switch=dict(base=switch.base, now=switch.now, stopped=switch.stopped)))


def exam(cases: list, settings: dict, workers: int = 4) -> dict:
    """用自己標好的題目考目前設定的分級器。每題 {prompt, level, history?, reply?}。"""
    def answer(case):
        talk = Session(settings)
        for earlier in case.get("history", []):
            talk.assess(earlier)
        if case.get("reply"):
            talk.heard(case["reply"])
        return talk.assess(case["prompt"]).level

    if not cases or any(case.get("level") not in LEVELS for case in cases):
        raise ValueError("每題都需要 level：" + "、".join(LEVELS))
    with ThreadPoolExecutor(max(1, workers)) as pool:
        got = list(pool.map(answer, cases))
    gaps = [LEVELS.index(g or "low") - LEVELS.index(c["level"]) for g, c in zip(got, cases)]
    return dict(total=len(cases), exact=sum(g == 0 for g in gaps), within_one=sum(abs(g) <= 1 for g in gaps),
                too_low=sum(g < 0 for g in gaps), too_high=sum(g > 0 for g in gaps),
                misses=[dict(index=i, expected=c["level"], got=g)
                        for i, (g, c) in enumerate(zip(got, cases)) if g != c["level"]])


def read_cases(path: str) -> list:
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)
