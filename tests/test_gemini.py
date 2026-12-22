import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from prompt_model_router import config, gemini
from tests.test_serve import PORT, Reply, fake_classify, headers

NAMES = ("gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon")


class OfficialTests(unittest.TestCase):
    """官方畫面＋金鑰。直接驅動處理器，上游用替身。"""

    def setUp(self):
        self.seen, self.refuse = [], set()
        self.answer = [dict(text="想一想", thought=True), dict(text="答案")]
        for patch in (mock.patch("prompt_model_router.session.classify", fake_classify),
                      mock.patch.dict(os.environ, GEMINI_API_KEY="k"),
                      mock.patch("prompt_model_router.serve.urllib.request.build_opener",
                                 lambda *a: SimpleNamespace(open=self.upstream))):
            patch.start()
            self.addCleanup(patch.stop)
        self.build(True)

    def build(self, switching):
        chooser = gemini.Chooser({**config.defaults(), "switching": switching}, "http://up.test")
        self.handler = type("Bound", (gemini.Handler,), dict(router=chooser.router, chooser=chooser, refused=set()))

    def upstream(self, request, timeout):
        if not request.data:
            return Reply(200, json.dumps(dict(models=[dict(name="models/" + n) for n in NAMES])).encode())
        body = json.loads(request.data)
        level = ((body.get("generationConfig") or {}).get("thinkingConfig") or {}).get("thinkingLevel")
        self.seen.append((request.full_url.split("/models/")[1].split(":")[0], level, body))
        if level in self.refuse:
            return Reply(400, b'{"error": "thinking level not supported"}')
        reply = Reply(200, b"data: " + json.dumps(dict(candidates=[dict(content=dict(parts=self.answer))])).encode()
                      + b"\r\n\r\n")
        reply.headers.replace_header("content-type", "text/event-stream")
        return reply

    def post(self, contents, model="gemini-4-neon", key="k", tools=True, think=None):
        body = dict(contents=contents, generationConfig=dict(thinkingConfig=think or dict(thinkingLevel="HIGH")))
        if tools:
            body["tools"] = [{}]
        data = json.dumps(body).encode()
        handler = self.handler.__new__(self.handler)
        handler.path = f"/v1beta/models/{model}:streamGenerateContent?alt=sse"
        handler.request_version, handler.requestline = "HTTP/1.0", ""
        handler.server = SimpleNamespace(server_address=("127.0.0.1", PORT))
        handler.headers = headers({"host": f"127.0.0.1:{PORT}", "x-goog-api-key": key,
                                   "content-length": str(len(data))})
        handler.rfile, handler.wfile = io.BytesIO(data), io.BytesIO()
        handler.do_POST()
        return handler.wfile.getvalue().decode()

    def ask(self, *texts, **options):
        contents = []
        for text in texts:
            contents += [dict(role="user", parts=[dict(text=f"<USER_REQUEST>{text}</USER_REQUEST>時間")]),
                         dict(role="model", parts=[dict(text="**推理等級｜Low**\n\n答案")])]
        return self.post(contents[:-1], **options)

    def test_model_and_level_follow_the_question(self):
        self.ask("low")
        self.ask("low", "xhigh")
        self.ask("low", "xhigh", "low")
        self.assertEqual([s[:2] for s in self.seen], [("gemini-4-hydrogen", "LOW"), ("gemini-4-neon", "XHIGH"),
                                                      ("gemini-4-neon", "LOW")])

    def test_switching_off_keeps_the_model(self):
        self.build(False)
        self.ask("low")
        self.assertEqual(self.seen[0][:2], ("gemini-4-neon", "LOW"))

    def test_changing_the_model_by_hand_wins(self):
        self.ask("low")
        self.ask("low", "low 2", model="gemini-4-carbon")
        self.assertEqual(self.seen[-1][0], "gemini-4-carbon")

    def test_label_is_shown_but_not_sent_back(self):
        shown = self.ask("low")
        self.assertIn("推理等級｜Low", shown)
        self.assertLess(shown.index("想一想"), shown.index("推理等級"))
        self.ask("low", "high")
        self.assertEqual(self.seen[-1][2]["contents"][1]["parts"][0]["text"], "答案")

    def test_label_waits_for_text_after_tools(self):
        self.answer = [dict(functionCall=dict(name="ls"))]
        self.assertNotIn("推理等級", self.ask("low"))
        self.answer = [dict(text="答案")]
        question = dict(role="user", parts=[dict(text="low")])
        steps = [question, dict(role="model", parts=[dict(functionCall=dict(name="ls"))]),
                 dict(role="user", parts=[dict(functionResponse=dict(name="ls"))])]
        self.assertIn("推理等級", self.post(steps))
        self.assertNotIn("推理等級", self.post(steps))
        self.assertEqual({s[1] for s in self.seen}, {"LOW"})

    def test_refused_level_steps_down(self):
        self.refuse = {"XHIGH"}
        self.assertIn("推理等級｜High", self.ask("xhigh"))
        self.assertEqual([s[1] for s in self.seen], ["XHIGH", "HIGH"])

    def test_background_old_models_and_strangers(self):
        self.ask("xhigh", tools=False)
        self.assertEqual(self.seen[-1][:2], ("gemini-4-neon", "HIGH"))
        self.ask("xhigh", think=dict(thinkingBudget=-1))
        self.assertEqual(self.seen[-1][2]["generationConfig"]["thinkingConfig"], dict(thinkingBudget=-1))
        before = len(self.seen)
        self.assertIn("403", self.ask("low", key="other"))
        self.assertEqual(len(self.seen), before)


class FakeAgent:
    """照 ACP 格式回話的替身。"""

    def __init__(self):
        self.lines, self.log = [], []
        self.model, self.level, self.count = "gemini-pro-orchestrator", None, 0
        self.stdin = SimpleNamespace(write=self.receive, flush=lambda: None)
        self.stdout = SimpleNamespace(readline=lambda: self.lines.pop(0) if self.lines else b"")
        self.ask_first = False

    def put(self, **data):
        self.lines.append(json.dumps(data).encode() + b"\n")

    def options(self):
        rows = [dict(id="model", currentValue=self.model, options=[dict(value=n) for n in NAMES])]
        if "orchestrator" not in self.model:
            rows.append(dict(id="thought_level", currentValue=self.level or "high",
                             options=[dict(value=v) for v in gemini.LEVELS]))
        return dict(configOptions=rows)

    def receive(self, raw):
        data = json.loads(raw)
        self.log.append(data)
        method, p = data.get("method"), data.get("params") or {}
        if method == "session/new":
            self.count += 1
            self.put(id=data["id"], result=dict(sessionId=f"s{self.count}", **self.options()))
        elif method == "session/set_config_option":
            if p["sessionId"] == "s1":
                setattr(self, "model" if p["configId"] == "model" else "level", p["value"])
            self.put(id=data["id"], result=self.options())
        elif method == "session/prompt":
            if self.ask_first:
                self.put(id=77, method="session/request_permission", params=dict(
                    sessionId=p["sessionId"], toolCall=dict(title="刪除\x1b[2J檔案"),
                    options=[dict(optionId="yes", name="同意"), dict(optionId="no", name="拒絕")]))
            text = "4" if p["sessionId"] != "s1" else "你好\x1b[31m"
            self.put(method="session/update", params=dict(sessionId=p["sessionId"], update=dict(
                sessionUpdate="agent_message_chunk", content=dict(type="text", text=text))))
            self.put(id=data["id"], result=dict(stopReason="end_turn"))


class ChatTests(unittest.TestCase):
    """Google 帳號登入的聊天視窗。"""

    def chat(self, **settings):
        self.agent = FakeAgent()
        talk = gemini.Chat(self.agent, {**config.defaults(), **settings}, "/work")
        with mock.patch("sys.stdout", io.StringIO()):
            talk.start()
        return talk

    def say(self, talk, text, typed="", level=fake_classify):
        with mock.patch("sys.stdout", io.StringIO()) as out, mock.patch("builtins.input", lambda *a: typed):
            if level:
                with mock.patch("prompt_model_router.session.classify", level):
                    talk.say(text)
            else:
                talk.say(text)
        return out.getvalue()

    def test_each_question_sets_model_and_level(self):
        talk = self.chat(switching=True)
        self.assertEqual(self.agent.model, "gemini-4-neon")
        self.assertIn("推理等級｜Low　模型｜gemini-4-hydrogen（自動）", self.say(talk, "low"))
        self.assertIn("推理等級｜Extra High　模型｜gemini-4-neon", self.say(talk, "xhigh"))
        self.assertEqual(self.say(talk, "[manual] low").splitlines()[0], "推理等級｜Extra High　模型｜gemini-4-neon")

    def test_own_small_model_judges_in_a_separate_conversation(self):
        talk = self.chat(classifier=dict(type="own"))
        self.assertIn("推理等級｜Extra High", self.say(talk, "一題", level=None))
        prompts = [d["params"]["sessionId"] for d in self.agent.log if d.get("method") == "session/prompt"]
        self.assertEqual(prompts, ["s2", "s1"])
        self.assertIn(dict(sessionId="s2", configId="model", value="gemini-4-hydrogen"),
                      [d["params"] for d in self.agent.log if "params" in d])

    def test_permission_is_always_asked(self):
        for typed, expected in (("1", dict(outcome="selected", optionId="yes")), ("", dict(outcome="cancelled")),
                                ("9", dict(outcome="cancelled"))):
            talk = self.chat()
            self.agent.ask_first = True
            shown = self.say(talk, "low", typed)
            self.assertNotIn("\x1b", shown)
            answer = next(d for d in self.agent.log if d.get("id") == 77)
            self.assertEqual(answer["result"]["outcome"], expected)

    def test_judge_and_one_shot_may_not_act(self):
        talk = self.chat(classifier=dict(type="own"))
        self.agent.ask_first = True
        self.say(talk, "一題", "1", level=None)
        answers = [d["result"]["outcome"]["outcome"] for d in self.agent.log if d.get("id") == 77]
        self.assertEqual(answers, ["cancelled", "selected"])
        talk.interactive = False
        self.assertEqual(talk.permit(dict(sessionId="s1")), dict(outcome="cancelled"))

    def test_failure_to_adjust_still_answers(self):
        talk = self.chat()
        with mock.patch.object(talk, "adjust", side_effect=RuntimeError("壞了")):
            shown = self.say(talk, "low")
        self.assertIn("沒有調整", shown)
        self.assertIn("你好", shown)

    def test_what_to_install_is_explained(self):
        for found, words in (({}, "找不到"), ({"gemini": "/bin/gemini"}, "GEMINI_API_KEY")):
            with mock.patch("shutil.which", found.get), mock.patch("sys.stderr", io.StringIO()) as err, \
                    mock.patch.dict(os.environ):
                os.environ.pop("GEMINI_API_KEY", None)
                self.assertEqual(gemini.run([]), 1)
            self.assertIn(words, err.getvalue())


if __name__ == "__main__":
    unittest.main()
