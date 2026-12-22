import io
import json
import unittest
import urllib.error
from email.message import Message
from types import SimpleNamespace
from unittest import mock

from prompt_model_router import serve

LEVELS = dict(low="small", medium="small", high="big", xhigh="big")
PORT = 8790


class Reply(io.BytesIO):
    def __init__(self, code, data):
        super().__init__(data)
        self.code = code
        self.headers = Message()
        self.headers["content-type"] = "application/json"


def fake_classify(text, *args, **kwargs):
    return next((level for level in ("xhigh", "high", "low") if level in text), "medium")


def headers(values):
    result = Message()
    for name, value in values.items():
        result[name] = value
    return result


class ServeTests(unittest.TestCase):
    """專案的測試不准開網路連線，所以直接驅動處理器，上游用替身。"""

    def setUp(self):
        self.seen, self.refuse = [], set()
        for target, value in (("prompt_model_router.session.classify", fake_classify),
                              ("prompt_model_router.serve.urllib.request.build_opener",
                               lambda *a: SimpleNamespace(open=self.upstream))):
            patch = mock.patch(target, value)
            patch.start()
            self.addCleanup(patch.stop)
        settings = dict(serve=dict(levels=LEVELS, upstream="http://upstream.test/v1"))
        self.handler = type("Bound", (serve.Handler,), dict(router=serve.Router(settings), refused=set()))

    def upstream(self, request, timeout):
        body = json.loads(request.data)
        self.seen.append((request.full_url, body, dict(request.header_items())))
        effort = body.get("reasoning_effort") or (body.get("reasoning") or {}).get("effort") \
            or (body.get("output_config") or {}).get("effort")
        if effort in self.refuse:
            return Reply(400, b'{"error": "unsupported reasoning effort"}')
        return Reply(200, b'{"id": "resp_1"}')

    def post(self, path, body, extra=None):
        data = json.dumps(body).encode()
        handler = self.handler.__new__(self.handler)
        handler.path, handler.request_version, handler.requestline = path, "HTTP/1.0", ""
        handler.server = SimpleNamespace(server_address=("127.0.0.1", PORT))
        handler.headers = headers({**{"host": f"127.0.0.1:{PORT}", "content-type": "application/json",
                                      "content-length": str(len(data)), "authorization": "Bearer client"},
                                   **(extra or {})})
        handler.rfile, handler.wfile = io.BytesIO(data), io.BytesIO()
        with mock.patch("sys.stderr", io.StringIO()):
            handler.do_POST()
        return int(handler.wfile.getvalue().split()[1])

    def last(self):
        return self.seen[-1][1]

    def chat(self, *texts, model="auto"):
        messages = []
        for text in texts:
            messages += [dict(role="user", content=text), dict(role="assistant", content="ok")]
        return self.post("/v1/chat/completions", dict(model=model, messages=messages[:-1]))

    def test_chat_routes_and_only_moves_up(self):
        self.chat("low one")
        self.assertEqual((self.last()["model"], self.last()["reasoning_effort"]), ("small", "low"))
        self.chat("low one", "xhigh two")
        self.assertEqual((self.last()["model"], self.last()["reasoning_effort"]), ("big", "xhigh"))
        self.chat("low one", "xhigh two", "low three")
        self.assertEqual((self.last()["model"], self.last()["reasoning_effort"]), ("big", "low"))
        self.assertEqual(self.seen[-1][0], "http://upstream.test/v1/chat/completions")
        self.assertEqual(self.seen[-1][2]["Authorization"], "Bearer client")

    def test_other_model_names_pass_through(self):
        self.chat("xhigh", model="mine")
        self.assertEqual(self.last()["model"], "mine")
        self.assertNotIn("reasoning_effort", self.last())

    def test_tool_results_and_injected_text_do_not_restart_a_turn(self):
        first = dict(role="user", content=[dict(type="text", text="<system-reminder>low</system-reminder>high task")])
        self.post("/v1/messages", dict(model="auto", messages=[first]))
        self.assertEqual((self.last()["model"], self.last()["output_config"]), ("big", {"effort": "high"}))
        with mock.patch("prompt_model_router.session.classify", side_effect=AssertionError("不該再分級")):
            tool = dict(role="user", content=[dict(type="tool_result", tool_use_id="1", content="low")])
            self.post("/v1/messages", dict(model="auto", messages=[first, dict(role="assistant", content="x"), tool]))
        self.assertEqual(self.last()["output_config"], {"effort": "high"})

    def test_each_level_can_use_its_own_service_and_client_key_stays_home(self):
        levels = dict(low="small", high=dict(model="big", upstream="http://other.test/v1", api_key_env="OTHER_KEY"),
                      xhigh=dict(model="local", upstream="http://127.0.0.1:1/v1"))
        with mock.patch.dict("os.environ", {"OTHER_KEY": "theirs"}):
            router = serve.Router(dict(serve=dict(levels=levels, upstream="http://upstream.test/v1")))
            self.handler = type("Bound", (serve.Handler,), dict(router=router, refused=set()))
            secret = {"cookie": "c=1", "x-goog-api-key": "client"}
            history = [dict(role="user", content="low a"),
                       dict(role="assistant", content=[dict(type="thinking", thinking="t", signature="s"),
                                                       dict(type="text", text="ok")])]
            self.post("/v1/messages", dict(model="auto", messages=history[:1]), secret)
            url, _, sent = self.seen[-1]
            self.assertEqual((url, sent["Authorization"]), ("http://upstream.test/v1/messages", "Bearer client"))
            self.post("/v1/messages", dict(model="auto", messages=[*history, dict(role="user", content="high b")]), secret)
            url, body, sent = self.seen[-1]
            self.assertEqual((url, body["model"]), ("http://other.test/v1/messages", "big"))
            self.assertNotIn("client", json.dumps(sent))
            self.assertNotIn("Cookie", sent)
            self.assertEqual(sent["X-api-key"], "theirs")
            self.assertEqual([b["type"] for b in body["messages"][1]["content"]], ["text"])
            self.post("/v1/messages", dict(model="auto", messages=[dict(role="user", content="xhigh c")]), secret)
            url, _, sent = self.seen[-1]
            self.assertEqual(url, "http://127.0.0.1:1/v1/messages")
            self.assertNotIn("client", json.dumps(sent))
            self.assertNotIn("X-api-key", sent)

    def test_continuation_id_stays_on_its_service(self):
        levels = dict(low="small", high=dict(model="big", upstream="http://other.test/v1"))
        router = serve.Router(dict(serve=dict(levels=levels, upstream="http://upstream.test/v1")))
        key, _, _, _ = router.decide(dict(input="low start"))
        router.remember("resp_1", key)
        _, _, target, _ = router.decide(dict(input="high next", previous_response_id="resp_1"))
        self.assertEqual(target["model"], "small")

    def test_bad_level_settings_are_refused(self):
        for levels in (dict(low=dict(model="a", url="x")), dict(low=dict(model="a", api_key_env="PMR_NOT_SET")),
                       dict(low=dict(upstream="http://a"))):
            with self.assertRaises(ValueError):
                serve.options(dict(serve=dict(levels=levels)))

    def test_attributed_reminders_and_wrapped_queries(self):
        memory = '<system-reminder data-role="memory"><memory>xhigh</memory></system-reminder>'
        body = dict(model="auto", reasoning=dict(effort="xhigh"), reasoning_effort="xhigh", messages=[
            dict(role="user", content=[dict(type="text", text=memory),
                                       dict(type="text", text="<user_query>low one</user_query>")])])
        self.assertEqual(serve.conversation(body), (["low one"], ""))
        self.refuse = {"low"}
        self.assertEqual(self.post("/v1/chat/completions", body), 200)
        self.assertNotIn("reasoning_effort", self.last())
        self.assertNotIn("reasoning", self.last())

    def test_responses_continuation_by_previous_id(self):
        self.post("/v1/responses", dict(model="auto", input="xhigh start"))
        self.assertEqual(self.last()["reasoning"], {"effort": "xhigh"})
        self.post("/v1/responses", dict(model="auto", previous_response_id="resp_1",
                                        input=[dict(type="function_call_output", call_id="1", output="low")]))
        self.assertEqual((self.last()["model"], self.last()["reasoning"]), ("big", {"effort": "xhigh"}))

    def test_refused_effort_steps_down_and_is_remembered(self):
        self.refuse = {"xhigh", "high"}
        self.assertEqual(self.chat("xhigh"), 200)
        self.assertEqual(len(self.seen), 3)
        self.assertNotIn("reasoning_effort", self.last())
        self.chat("another xhigh")
        self.assertEqual(len(self.seen), 4)

    def test_rejects_foreign_host_and_form_posts(self):
        body = dict(model="auto", messages=[])
        self.assertEqual(self.post("/v1/chat/completions", body, {"host": "evil.example"}), 403)
        self.assertEqual(self.post("/v1/chat/completions", body, {"content-type": "text/plain"}), 415)
        self.assertEqual(self.seen, [])

    def test_levels_are_required_and_filled(self):
        with self.assertRaises(ValueError):
            serve.options({})
        levels = serve.options(dict(serve=dict(levels=dict(medium="b", xhigh="c"))))["levels"]
        self.assertEqual([levels[n]["model"] for n in levels], ["b", "b", "b", "c"])


if __name__ == "__main__":
    unittest.main()
