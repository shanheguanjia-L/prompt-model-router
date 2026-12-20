"""離線測試用代理。直接回傳收到的檔位，讓測試比對標籤與實際送出的值。"""

import json
import os
from pathlib import Path
import sys
from uuid import uuid4

LEVELS = ["low", "medium", "high", "xhigh"]
SESSION = str(uuid4())


def send(**data):
    print(json.dumps(data), flush=True)


def codex(data):
    if data.get("method") != "turn/start":
        send(id=data["id"], result={})
        return
    p = data["params"]
    level = p["effort"]
    assert level == p["collaborationMode"]["settings"]["reasoning_effort"]
    turn = str(uuid4())
    thread = p["threadId"]
    log = (
        Path(os.environ["CODEX_HOME"])
        / f"sessions/2026/01/01/rollout-test-{thread}.jsonl"
    )
    log.parent.mkdir(exist_ok=True, parents=True)
    with log.open("a", encoding="utf-8") as f:
        print(
            json.dumps(
                dict(type="turn_context", payload=dict(turn_id=turn, effort=level))
            ),
            file=f,
        )
    send(
        method="item/completed",
        params=dict(
            threadId=thread,
            turnId=turn,
            item=dict(type="agentMessage", id=turn, text=level, phase="final_answer"),
        ),
    )


def claude(data, level):
    if data.get("type") == "control_request":
        req = data["request"]
        name = req["subtype"]
        reply = {}
        if name == "initialize":
            reply = dict(models=[dict(value="fixture", supportedEffortLevels=LEVELS)])
        elif name == "apply_flag_settings":
            level = req["settings"]["effortLevel"]
        elif name == "get_settings":
            reply = dict(applied=dict(model="fixture", effort=level))
        send(
            type="control_response",
            response=dict(
                subtype="success", request_id=data["request_id"], response=reply
            ),
        )
    elif data.get("type") == "user":
        send(
            type="assistant",
            message=dict(id=str(uuid4()), content=[dict(type="text", text=level)]),
        )
        send(type="result", result=level)
    return level


def option(key, current, values):
    return dict(
        id=key,
        name=key,
        type="select",
        category=key,
        currentValue=current,
        options=[dict(value=v, name=v) for v in values],
    )


def gemini(data, level):
    if "id" not in data or "method" not in data:
        return level
    method, p = data["method"], data.get("params", {})
    model = "gemini-4-neon"
    result = {}
    if method == "initialize":
        result = dict(
            protocolVersion=1,
            agentCapabilities=dict(loadSession=True),
            agentInfo=dict(name="Antigravity ACP Server", version="1.6.1"),
            authMethods=[],
        )
    if method in ("session/new", "session/load", "session/set_config_option"):
        if p.get("configId") == "thought_level":
            level = p["value"]
        result["configOptions"] = [
            option("model", model, [model]),
            option("thought_level", level, LEVELS),
            option("mode", "default", ["default", "auto"]),
        ]
        if method != "session/set_config_option":
            result.update(
                sessionId=SESSION,
                modes=dict(
                    currentModeId="default",
                    availableModes=[dict(id="default", name="Default")],
                ),
                models=dict(
                    currentModelId=model + "-" + level,
                    availableModels=[
                        dict(modelId=model + "-" + v, name="Gemini Neon " + v)
                        for v in LEVELS
                    ],
                ),
            )
    if method == "session/prompt":
        send(
            jsonrpc="2.0",
            method="session/update",
            params=dict(
                sessionId=SESSION,
                update=dict(
                    sessionUpdate="agent_message_chunk",
                    content=dict(type="text", text=level),
                ),
            ),
        )
        result = {"stopReason": "end_turn"}
    send(jsonrpc="2.0", id=data["id"], result=result)
    return level


if __name__ == "__main__":
    if "--version" in sys.argv:
        print("1.6.1")
        sys.exit()
    effort = "high"
    for line in sys.stdin:
        message = json.loads(line)
        if sys.argv[1] == "codex":
            codex(message)
        elif sys.argv[1] == "claude":
            effort = claude(message, effort)
        else:
            effort = gemini(message, effort)
