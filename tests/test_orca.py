"""Claude 與 Gemini 的選檔、顯示、隔離、降級及回復測試，不呼叫模型。"""

from copy import deepcopy
from pathlib import Path
import sys
import json
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.orca import chat as c, codex, scope
from prompt_model_router import codex as native
from prompt_model_router.labels import ReplyLabel, recorded_effort
from scripts.orca.bridge import Pipe


class Effort(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for item in (
            patch.object(scope, "ROOT", self.root),
            patch.object(Path, "home", return_value=self.root),
        ):
            item.start()
            self.addCleanup(item.stop)
        self.settings = dict(model="claude-test", effort="high")
        self.changes = []
        self.supported = list(c.LEVELS)
        self.model = "gemini-4-neon"
        self.lev = "high"
        self.cl = c.Claude(self.cl_rpc)
        self.cl.incoming(
            dict(
                type="control_request",
                request_id="0",
                request=dict(subtype="initialize"),
            )
        )
        self.cl.outgoing(
            dict(
                type="control_response",
                response=dict(
                    request_id="0",
                    subtype="success",
                    response={
                        "models": [
                            dict(
                                value="claude-test",
                                supportedEffortLevels=self.supported,
                            )
                        ]
                    },
                ),
            )
        )
        self.ag = c.Antigravity(self.ag_rpc, lambda cwd: cwd == "/test")
        self.session()

    def session(self, cwd="/test"):
        self.ag.incoming(dict(method="session/new", id=1, params=dict(cwd=cwd)))
        self.ag.outgoing(
            dict(id=1, result=dict(sessionId="test", configOptions=self.opts()))
        )

    def opts(self):
        return [
            dict(id="model", currentValue=self.model),
            dict(
                id="thought_level",
                currentValue=self.lev,
                options=[dict(value=k) for k in self.supported],
            ),
        ]

    def cl_rpc(self, name, params):
        if name == "get_settings":
            return {"applied": self.settings.copy()}
        self.assertEqual(name, "apply_flag_settings")
        self.settings["effort"] = params["settings"]["effortLevel"]
        self.changes.append(self.settings["effort"])
        return {}

    def ag_rpc(self, name, params):
        self.assertEqual(
            (name, params["configId"]), ("session/set_config_option", "thought_level")
        )
        self.lev = params["value"]
        self.changes.append(self.lev)
        return dict(configOptions=self.opts())

    def turn(self, agent, text="翻譯成英文"):
        msg = (
            dict(type="user", message=dict(content=text))
            if agent == self.cl
            else dict(
                method="session/prompt",
                id=2,
                params=dict(sessionId="test", prompt=[dict(type="text", text=text)]),
            )
        )
        before = deepcopy(msg)
        agent.incoming(msg)
        self.assertEqual(msg, before)
        agent.outgoing(dict(type="result", id=2, result={}))

    def test_levels(self):
        for agent in [self.cl, self.ag]:
            for q, want in [
                ("翻譯成英文", "low"),
                ("新增單元測試", "medium"),
                ("撰寫正式環境的資料庫遷移腳本", "high"),
                ("除錯偶發死鎖", "xhigh"),
                ("繼續", "xhigh"),
                ("[low] 調整文件", "low"),
                ("[手動] 翻譯成英文", "high"),
            ]:
                self.turn(agent, q)
                self.assertEqual(agent.current, want)

    def test_manual_and_disabled(self):
        for agent in [self.cl, self.ag]:
            for flag in (
                self.root / "off",
                self.root / ".config/prompt-model-router/off",
            ):
                flag.parent.mkdir(parents=True, exist_ok=True)
                self.turn(agent)
                self.assertEqual(agent.current, "low")
                flag.touch()
                self.turn(agent)
                self.assertEqual(agent.current, "high")
                flag.unlink()
            self.turn(agent)
            self.turn(agent, "/help")
            self.assertEqual(agent.current, "high")

    def test_high_cap(self):
        self.supported.remove("xhigh")
        self.session()
        for agent in (self.cl, self.ag):
            self.turn(agent, "[xhigh] 翻譯成英文")
            self.assertEqual(agent.current, "high")
        self.assertFalse(self.changes)

    def test_claude_with_antigravity(self):
        self.model = "claude-opus-5-5"
        self.supported.remove("xhigh")
        self.session()
        self.turn(self.ag)
        self.assertEqual(self.ag.current, "low")
        self.turn(self.ag, "[xhigh] 調整文件")
        self.assertEqual((self.ag.current, self.ag.model), ("high", self.model))

    def test_no_levels(self):
        self.supported.clear()
        self.session()
        for agent in (self.cl, self.ag):
            self.turn(agent)
            self.assertIsNone(agent.current)
            self.assertIn("未確認", agent.stamp("測試"))
        self.assertFalse(self.changes)

    def test_no_scope(self):
        self.session("/other")
        self.turn(self.ag)
        self.assertIsNone(self.ag.session)
        self.model = "gemini-pro-orchestrator"
        self.session()
        self.turn(self.ag)
        self.assertIsNone(self.ag.current)
        self.settings["ultracode"] = True
        self.turn(self.cl)
        self.assertFalse(self.changes)

    def test_response_beats_target(self):
        self.ag.rpc = lambda *args: dict(configOptions=self.opts())
        self.cl.rpc = lambda *args: dict(applied=self.settings.copy())
        for agent in (self.cl, self.ag):
            self.turn(agent)
            self.assertEqual(agent.current, "high")
            self.assertEqual(
                agent.stamp("**推理等級｜Low**\n\n測試"), "**推理等級｜High**\n\n測試"
            )

    def test_timeout_and_retry(self):
        self.ag.rpc = Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            self.turn(self.ag)
        self.assertIsNone(self.ag.current)
        self.ag.outgoing(dict(id=2, result={}))
        self.ag.rpc = self.ag_rpc
        self.turn(self.ag, "[high] 翻譯成英文")
        self.assertEqual(self.changes, ["high"])

    def test_own_control_only(self):
        fake = Pipe(None, "antigravity", [])
        self.assertFalse(fake.control({"id": "other", "result": {}}))
        self.assertTrue(fake.control({"id": fake.prefix + "10", "result": {}}))
        self.assertFalse(
            fake.control({"id": fake.prefix + "10", "method": "session/update"})
        )

    def test_claude_messages(self):
        self.cl.incoming(
            dict(type="user", isSynthetic=True, message=dict(content="翻譯成英文"))
        )
        self.assertFalse(self.cl.busy)
        self.cl.incoming(dict(type="user", message=dict(content="翻譯成英文")))

        def msg(kind="text"):
            return dict(
                type="assistant",
                message=dict(id="a", content=[dict(type=kind, text="測試")]),
            )

        self.assertFalse(self.cl.outgoing(dict(msg(), parent_tool_use_id="abc")))
        self.assertTrue(self.cl.outgoing(msg()))
        self.assertFalse(self.cl.outgoing(msg()))
        self.assertFalse(self.cl.outgoing(msg("tool_use")))
        self.assertTrue(self.cl.outgoing(msg()))

    def test_gemini_chunks(self):
        self.ag.incoming(
            dict(
                id=2,
                method="session/prompt",
                params=dict(sessionId="test", prompt="翻譯成英文"),
            )
        )

        def emit(sid="test", kind="agent_message_chunk"):
            return self.ag.outgoing(
                dict(
                    method="session/update",
                    params=dict(
                        sessionId=sid,
                        update=dict(
                            sessionUpdate=kind, content=dict(type="text", text="測試")
                        ),
                    ),
                )
            )

        self.assertFalse(emit("unrelated"))
        self.assertFalse(emit(kind="agent_thought_chunk"))
        self.assertTrue(emit())
        self.assertFalse(emit())
        self.assertFalse(emit(kind="tool_call"))
        self.assertTrue(emit())

    def test_pasted_context(self):
        text = (
            "[Conversation context carried over ... 偶發死鎖\n"
            + c.HEADER
            + "\n翻譯成英文"
        )
        for agent in (self.cl, self.ag):
            self.turn(agent, text)
            self.assertEqual(agent.current, "low")


THREAD = "019a11c6-1234-1234-1234-123456789abc"


def event(method, turn="one", thread=THREAD, **kwargs):
    return (
        json.dumps(
            dict(method=method, params=dict(turnId=turn, threadId=thread, **kwargs)),
            ensure_ascii=False,
        ).encode()
        + b"\n"
    )


def reply(text, phase="final_answer"):
    return dict(type="agentMessage", phase=phase, id="msg", text=text)


class ReplyTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name)
        self.display = ReplyLabel(self.home)
        log = self.home / "sessions/2026/12/20" / f"rollout-time-{THREAD}.jsonl"
        log.parent.mkdir(parents=True)
        self.log = log
        for turn, effort in [("one", "low"), ("two", "xhigh")]:
            with log.open("a") as file:
                print(
                    json.dumps(
                        dict(
                            type="turn_context",
                            payload=dict(turn_id=turn, effort=effort),
                        )
                    ),
                    file=file,
                )

    def send(self, method, **args):
        data = event(method, **args)
        return json.loads(self.display.forward(data, THREAD))["params"]

    def test_each_turn(self):
        original = self.log.read_bytes()
        for key, expected in [
            ("one", "Low"),
            ("two", "Extra High"),
            ("other", "未確認"),
        ]:
            actual = self.send("item/completed", turn=key, item=reply("結果"))["item"]
            self.assertEqual(actual, reply(f"**推理等級｜{expected}**\n\n結果"))
        self.assertEqual(original, self.log.read_bytes())

    def test_stream(self):
        self.send("item/started", item=reply(""))
        result = "".join(
            self.send("item/agentMessage/delta", itemId="msg", delta=v)["delta"]
            for v in ("", "第一行", "第二行")
        )
        item = self.send("item/completed", item=reply("第一行第二行"))["item"]
        self.assertEqual(result, item["text"])
        self.assertEqual(result.count("推理等級"), 1)
        self.assertEqual(self.send("item/completed", item=item)["item"], item)

    def test_no_cross_talk(self):
        for raw in [
            b"bad data\n",
            event("item/completed", thread="other", item=reply("結果")),
            event("item/started", item=reply("", "commentary")),
            event("item/agentMessage/delta", itemId="msg", delta="進度"),
            event("item/completed", item=reply("進度", "commentary")),
            event("item/completed", item={"type": "commandExecution", "id": "3"}),
            event("item/completed", item={"type": "userMessage", "id": "1"}),
            event(
                "item/completed",
                item=reply("已隱藏") | {"moderation": {"state": "blocked"}},
            ),
        ]:
            self.assertEqual(self.display.forward(raw, THREAD), raw)

    def test_missing_record(self):
        self.log.unlink()
        self.assertIn(
            "未確認", self.send("item/completed", item=reply("結果"))["item"]["text"]
        )
        with self.assertRaises(ValueError):
            recorded_effort(self.home, "../other", "one")


class CodexTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        for p in [
            patch.object(codex, "paused", return_value=False),
            patch.object(native, "supported", return_value=set(c.LEVELS)),
        ]:
            p.start()
            self.addCleanup(p.stop)
        self.router = codex.Router(self.base)
        self.send("initialize", clientInfo={"name": "orca_desktop"})
        self.send("thread/start", cwd=str(self.base))

    def send(self, method, **params):
        return json.loads(
            self.router.process(json.dumps(dict(method=method, params=params)).encode())
        )["params"]

    def turn(self, text, thread="first", **options):
        value = dict(
            input=[dict(type="text", text=text)],
            threadId=thread,
            clientUserMessageId="id",
            approvalPolicy="on-request",
            effort="high",
            collaborationMode=dict(
                mode="plan", settings=dict(reasoning_effort="high", model="test")
            ),
        )
        value.update(options)
        result = self.send("turn/start", **value)
        selected = result["effort"]
        value["effort"] = value["collaborationMode"]["settings"]["reasoning_effort"] = (
            selected
        )
        self.assertEqual(value, result)
        return selected

    def test_threads(self):
        self.assertEqual(self.turn("除錯偶發死鎖"), "xhigh")
        self.assertEqual(self.turn("繼續"), "xhigh")
        self.assertEqual(self.turn("繼續", "second"), "low")
        self.assertEqual(self.turn("[手動] 新增測試"), "high")

    def test_ignore(self):
        for option in (
            dict(outputSchema={}),
            dict(clientUserMessageId=None),
            dict(cwd=str(self.base.parent)),
        ):
            self.assertEqual(self.turn("Hello", **option), "high")
        self.send("thread/start", cwd=str(self.base), ephemeral=True)
        self.assertEqual(self.turn("Hello"), "high")
        self.send("initialize", clientInfo={"name": "other"})
        self.send("thread/start", cwd=str(self.base))
        self.assertEqual(self.turn("Hello"), "high")

    def test_workspace(self):
        sub = self.base / "project"
        sub.mkdir()
        self.assertTrue(scope.in_scope(sub, [str(self.base)]))
        self.assertFalse(scope.in_scope(self.base, [str(sub)]))
        self.assertFalse(scope.in_scope(".", [str(self.base)]))
        if sys.platform == "linux":
            outside = sub / "other"
            outside.symlink_to(self.base, target_is_directory=True)
            self.assertFalse(scope.in_scope(outside, [str(sub)]))
