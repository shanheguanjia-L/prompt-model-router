"""前文判斷、可替換分級器、換模型與通用介面。不呼叫任何模型。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from prompt_model_router import classifier, config, route, session, switching
from prompt_model_router import codex as native, labels
from scripts.orca import chat, codex, scope

FAKE = [sys.executable, "-c", "import sys,json; json.load(sys.stdin); print(4)"]
IDS = ["claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6", "claude-fable-5-2"]
HAIKU, SONNET, OPUS, FABLE = IDS


def settings(**extra):
    return config.merge(config.defaults(), extra)


class Isolated(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for item in (patch.object(Path, "home", return_value=self.root), patch.object(scope, "ROOT", self.root),
                     patch.dict(os.environ, {"PMR_CONFIG": str(self.root / "auto.json")})):
            item.start()
            self.addCleanup(item.stop)


class Settings(Isolated):
    def test_defaults_are_offline_and_never_switch(self):
        value = config.load()
        self.assertEqual((value["classifier"]["type"], value["switching"]), ("rules", False))
        with patch("subprocess.run") as run, patch("urllib.request.build_opener") as net:
            self.assertEqual(route.route({"prompt": "證明這個組合恆等式", "agent": "claude", "current_model": OPUS,
                                          "available_models": IDS}, value)["model"], OPUS)
        run.assert_not_called()
        net.assert_not_called()

    def test_user_file_overrides_one_agent_and_bad_file_falls_back(self):
        config.path().write_text(json.dumps({"switching": True, "models": {"mine": {"ladder": ["small", "big"]}},
                                             "context": "yes"}))
        value = config.load()
        self.assertTrue(value["switching"])
        self.assertIs(value["context"], True)
        self.assertEqual(sorted(value["models"]), ["antigravity", "claude", "codex", "mine"])
        config.path().write_text("{")
        with patch("sys.stderr"):
            self.assertEqual(config.load(), config.defaults())


class Packaged(Isolated):
    def test_installed_bundle_reads_its_own_data(self):
        # 安裝版是壓縮檔，只跑原始碼測不到讀不到資料的問題。
        from scripts.orca import setup
        target = self.root / "router.pyz"
        setup.bundle(target)
        code = "import sys; sys.path.insert(0, sys.argv[1]); from prompt_model_router import config; " \
               "from orca import chat; print(config.load()['switching'])"
        done = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(target)], capture_output=True,
                              encoding="utf-8", cwd=self.root)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "False"), done.stderr)


class Classifiers(Isolated):
    def test_command_backend_and_failures(self):
        self.assertEqual(classifier.classify("任何題目", {"type": "command", "command": FAKE}), "xhigh")
        for bad in ([sys.executable, "-c", "print('maybe 3')"], [sys.executable, "-c", "raise SystemExit(1)"],
                    ["/no/such/program"], "not-a-list"):
            self.assertIsNone(classifier.classify("題目", {"type": "command", "command": bad}))
        self.assertIsNone(classifier.classify("題目", {"type": "unknown"}))
        with patch.dict(os.environ, {classifier.GUARD: "1"}):
            self.assertIsNone(classifier.classify("題目", {"type": "command", "command": FAKE}))

    def test_http_backends(self):
        seen = []

        def post(url, headers, body, timeout):
            seen.append((url, headers, body))
            if "messages" in url:
                return {"stop_reason": "end_turn", "content": [{"type": "thinking"}, {"type": "text", "text": "3"}]}
            return {"choices": [{"message": {"content": "<think>x 1</think>\n2"}}]}

        with patch.object(classifier, "_post", post), patch.dict(os.environ, {"KEY_A": "secret"}):
            self.assertEqual(classifier.classify("q", {"type": "anthropic", "model": "m", "api_key_env": "KEY_A"}),
                             "high")
            self.assertEqual(classifier.classify("q", {"type": "openai", "model": "m", "api_key_env": "UNSET",
                                                       "url": "http://localhost:11434/v1/chat/completions"}),
                             "medium")
            self.assertIsNone(classifier.classify("q", {"type": "anthropic", "model": "m", "api_key_env": "UNSET"}))
        self.assertEqual(seen[0][1]["x-api-key"], "secret")
        self.assertEqual(seen[0][2]["output_config"], {"effort": "low"})
        self.assertEqual(seen[1][1], {})

    def test_cli_backend_uses_configured_executable(self):
        with patch.object(classifier, "_run", return_value=json.dumps({"result": "1", "is_error": False})) as run:
            self.assertEqual(classifier.classify("q", {"type": "claude-cli", "model": "m",
                                                       "executable": ["node", "cli.js"]}), "low")
        self.assertEqual(run.call_args[0][0][:5], ["node", "cli.js", "-p", "--model", "m"])


    def test_config_test_reports_a_broken_classifier(self):
        from prompt_model_router.cli import main
        for command, code in ((FAKE, 0), (["/no/such/program"], 1)):
            config.path().write_text(json.dumps({"classifier": {"type": "command", "command": command}}))
            with patch("sys.stdout"):
                self.assertEqual(main(["config", "--test"]), code)


class Context(Isolated):
    def test_follow_up_failure_and_forced(self):
        talk = session.Session(settings())
        first = talk.assess("Debug an intermittent deadlock").level
        self.assertEqual(first, "xhigh")
        self.assertEqual(talk.assess("翻譯成英文").level, "low")
        self.assertEqual(talk.assess("繼續").level, "xhigh")
        self.assertEqual(talk.assess("[low] 再看一次").level, "low")
        self.assertIsNone(talk.assess("/clear").level)
        self.assertTrue(talk.assess("[manual] 好").manual)
        other = session.Session(settings())
        other.assess("新增單元測試")
        self.assertEqual(other.assess("還是不行").reason, "failed")

    def test_classifier_cannot_lower_risk_floor(self):
        with patch.object(session, "classify", return_value="low"):
            self.assertEqual(session.Session(settings()).assess("撰寫正式環境的資料庫遷移腳本").level, "high")
            self.assertEqual(session.Session(settings()).assess("新增單元測試").level, "low")


class Switching(Isolated):
    def test_newest_family_member_from_any_naming(self):
        names = IDS + ["claude-opus-5-10", "claude-opus-9-preview", "opus", "vendor/big-3", "llama3:8b"]
        self.assertEqual(switching.match("opus", names), "claude-opus-5-10")
        self.assertEqual(switching.match("llama3:8b", names), "llama3:8b")
        self.assertIsNone(switching.match("missing", names))

    def test_policy(self):
        table = settings()["models"]["claude"]
        switch = switching.Switch(table)
        self.assertEqual(switch.pick("low", "prompt", OPUS + "[1m]", IDS), SONNET)
        self.assertEqual(switch.pick("high", "prompt", OPUS + "[1m]", IDS), OPUS + "[1m]")
        self.assertEqual(switch.pick("low", "prompt", OPUS + "[1m]", IDS), OPUS + "[1m]")
        for base, level, want in ((FABLE, "xhigh", FABLE), (HAIKU, "low", HAIKU), ("my-model", "low", "my-model")):
            self.assertEqual(switching.Switch(table).pick(level, "prompt", base, IDS), want)
        self.assertEqual(switching.Switch(table, resumed=True).pick("low", "prompt", OPUS, IDS), OPUS)
        self.assertEqual(switching.Switch(None).pick("low", "prompt", OPUS, IDS), OPUS)


class Route(Isolated):
    def test_state_round_trip(self):
        value = settings(switching=True)
        ask = dict(prompt="翻譯成英文", agent="claude", current_model=OPUS, available_models={m: ["low", "high"] for m in IDS})
        first = route.route(ask, value)
        self.assertEqual((first["model"], first["effort"]), (SONNET, "low"))
        second = route.route(dict(ask, prompt="Debug an intermittent deadlock", current_model=SONNET,
                                  state=json.loads(json.dumps(first["state"]))), value)
        self.assertEqual((second["model"], second["level"], second["effort"]), (OPUS, "xhigh", "high"))
        changed = route.route(dict(ask, current_model=FABLE, state=second["state"]), value)
        self.assertEqual(changed["model"], FABLE)
        self.assertTrue(changed["state"]["switch"]["stopped"])
        with self.assertRaises(ValueError):
            route.route({}, value)

    def test_exam(self):
        result = route.exam([{"prompt": "翻譯成英文", "level": "low"}, {"prompt": "新增單元測試", "level": "xhigh"}],
                            settings())
        self.assertEqual((result["total"], result["exact"], result["too_low"]), (2, 1, 1))
        with self.assertRaises(ValueError):
            route.exam([{"prompt": "x", "level": "L9"}], settings())


class Adapters(Isolated):
    def claude(self, value):
        self.state = dict(model=OPUS, effort="high")

        def rpc(method, params):
            if method == "set_model":
                self.state["model"] = params["model"]
            if method == "apply_flag_settings":
                self.state["effort"] = params["settings"]["effortLevel"]
            return {"applied": dict(self.state)}

        agent = chat.Claude(rpc, value)
        agent.initialized = True
        agent.models = {m: list(session.LEVELS) for m in IDS}
        return agent

    def ask(self, agent, text):
        agent.busy = False
        agent.incoming(dict(type="user", message=dict(content=text)))
        out = dict(type="assistant", message=dict(id=text, content=[dict(type="text", text="答")]))
        agent.outgoing(out)
        return out["message"]["content"][0]["text"]

    def test_claude_switches_and_labels(self):
        agent = self.claude(settings(switching=True))
        self.assertIn(f"Low**　模型｜{SONNET}（自動）", self.ask(agent, "翻譯成英文"))
        self.assertIn(f"Extra High**　模型｜{OPUS}\n", self.ask(agent, "Debug an intermittent deadlock"))
        agent.incoming(dict(type="control_request", request_id="m", request=dict(subtype="set_model")))
        self.assertNotIn("模型｜", self.ask(agent, "翻譯成英文"))
        self.assertEqual(self.state["model"], OPUS)

    def test_claude_default_keeps_model_and_english_label(self):
        agent = self.claude(settings(language="en"))
        self.assertEqual(self.ask(agent, "翻譯成英文"), "**Reasoning effort: Low**\n\n答")
        self.assertEqual(self.state["model"], OPUS)
        self.assertEqual(labels.EXISTING.sub("", "**Reasoning effort: Low**  Model: a-1 (auto)\n\nx"), "x")

    def test_codex_switches_then_stops_on_user_change(self):
        ids = ["gpt-6.3-astra", "gpt-6.2-sol"]
        (self.root / ".codex").mkdir()
        (self.root / ".codex/models_cache.json").write_text(json.dumps({"models": [
            dict(slug=m, visibility="list", supported_reasoning_levels=[dict(effort=x) for x in session.LEVELS])
            for m in ids]}))
        with patch.dict(os.environ, {"CODEX_HOME": str(self.root / ".codex")}):
            router = codex.Router(self.root.resolve(), settings(switching=True))
            router.process(b'{"method":"initialize","params":{"clientInfo":{"name":"orca_desktop"}}}\n')
            router.process(json.dumps(dict(method="thread/start", params=dict(cwd=str(self.root)))).encode())

            def send(text, model):
                data = dict(method="turn/start", params=dict(
                    threadId="t", clientUserMessageId="u", input=[dict(type="text", text=text)],
                    collaborationMode=dict(mode="default", settings=dict(model=model, reasoning_effort="high"))))
                out = json.loads(router.process(json.dumps(data).encode()))
                return out["params"]["collaborationMode"]["settings"]

            self.assertEqual(send("翻譯成英文", ids[0])["model"], ids[1])
            self.assertEqual(router.label.model, (ids[1], True))
            self.assertEqual(send("Debug an intermittent deadlock", ids[0]), dict(model=ids[0], reasoning_effort="xhigh"))
            self.assertEqual(send("翻譯成英文", "other")["model"], "other")


if __name__ == "__main__":
    unittest.main()
