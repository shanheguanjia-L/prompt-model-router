import base64
import io
import json
import struct
import unittest
from unittest import mock

from prompt_model_router import codex, config

CATALOG = [dict(slug=s, visibility="list", supported_reasoning_levels=[dict(effort=e) for e in codex.LEVELS])
           for s in ("gpt-6-luna", "gpt-6.2-sol", "gpt-6.3-astra")]


def fake_classify(text, *args, **kwargs):
    return next((level for level in ("xhigh", "high", "low") if level in text), "medium")


def masked(data, first=0x81, key=b"\x01\x02\x03\x04"):
    size = len(data)
    head = bytes([first]) + (bytes([0x80 | size]) if size < 126 else b"\xfe" + struct.pack(">H", size))
    return head + key + bytes(b ^ key[n % 4] for n, b in enumerate(data))


class SocketTests(unittest.TestCase):
    def test_reads_fragments_long_messages_and_pings(self):
        pings = []
        text = ("繁體" * 200).encode()
        stream = io.BytesIO(masked(b"ab", 0x01) + masked(b"hi", 0x89) + masked(b"cd", 0x80) + masked(text)
                            + masked(b"", 0x88))
        self.assertEqual(codex.read_message(stream, pings.append), b"abcd")
        self.assertEqual(pings, [b"hi"])
        self.assertEqual(codex.read_message(stream, pings.append), text)
        with self.assertRaises(EOFError):
            codex.read_message(stream, pings.append)

    def test_unmasked_or_cut_messages_end_the_connection(self):
        for data in (codex.frame(b"x"), masked(b"abcdef")[:-2], b""):
            with self.assertRaises(EOFError):
                codex.read_message(io.BytesIO(data), None)

    def test_frame_lengths(self):
        self.assertEqual(codex.frame(b"x" * 125)[:2], b"\x81\x7d")
        self.assertEqual(codex.frame(b"x" * 126)[:4], b"\x81\x7e\x00\x7e")
        self.assertEqual(codex.frame(b"x" * 65536)[:10], b"\x81\x7f" + struct.pack(">Q", 65536))

    def test_only_our_screen_may_connect(self):
        def ask(auth):
            nonce = base64.b64encode(b"the sample nonce").decode()
            return io.BytesIO(f"GET / HTTP/1.1\r\n{auth}Sec-WebSocket-Key: {nonce}\r\n\r\n".encode())

        # RFC 6455 的範例值。
        self.assertIn(b"s3pPLMBiTxaQ9kYGzzhZRbK+xOo=", codex.shake(ask("Authorization: Bearer good\r\n"), "good"))
        for auth in ("", "Authorization: Bearer bad\r\n"):
            with self.assertRaises(PermissionError):
                codex.shake(ask(auth), "good")


class LinkTests(unittest.TestCase):
    def setUp(self):
        for target, value in (("prompt_model_router.session.classify", fake_classify),
                              ("prompt_model_router.codex._catalog", lambda: CATALOG)):
            patch = mock.patch(target, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.sent = []

    def link(self, **settings):
        return codex.Link({**config.defaults(), **settings}, lambda data: self.sent.append(json.loads(data)))

    def begin(self, link, thread="t1", model="gpt-6.2-sol", **params):
        link.outgoing(json.dumps(dict(id=1, method="thread/start", params=params)).encode())
        link.incoming(json.dumps(dict(id=1, result=dict(thread=dict(id=thread), model=model))).encode())

    def turn(self, link, text, thread="t1", model="gpt-6.2-sol", mode=True, **params):
        p = dict(threadId=thread, clientUserMessageId="u", turnTrigger="user", input=[dict(type="text", text=text)],
                 model=model, effort=None, **params)
        if mode:
            p["collaborationMode"] = dict(mode="default", settings=dict(model=model, reasoning_effort=None))
        raw = json.dumps(dict(id=2, method="turn/start", params=p)).encode()
        out = link.outgoing(raw)
        return None if out == raw else json.loads(out)["params"]

    def test_effort_follows_each_question(self):
        link = self.link()
        self.begin(link)
        for text in ("low", "xhigh", "low"):
            p = self.turn(link, text)
            self.assertEqual((p["effort"], p["collaborationMode"]["settings"]["reasoning_effort"]), (text, text))
            self.assertEqual(p["model"], "gpt-6.2-sol")

    def test_model_goes_up_and_stays(self):
        link = self.link(switching=True)
        self.begin(link)
        used = [self.turn(link, text)["collaborationMode"]["settings"]["model"] for text in ("low", "xhigh", "low")]
        self.assertEqual(used, ["gpt-6.2-sol", "gpt-6.3-astra", "gpt-6.3-astra"])

    def test_resumed_conversation_keeps_its_model(self):
        p = self.turn(self.link(switching=True), "xhigh", thread="old")
        self.assertEqual((p["model"], p["effort"]), ("gpt-6.2-sol", "xhigh"))

    def test_exec_without_mode_or_model(self):
        link = self.link(switching=True)
        self.begin(link)
        p = self.turn(link, "xhigh", model=None, mode=False)
        self.assertEqual((p["model"], p["effort"]), ("gpt-6.3-astra", "xhigh"))

    def test_background_and_manual_turns_are_untouched(self):
        link = self.link(switching=True)
        self.begin(link)
        self.assertIsNone(self.turn(link, "xhigh", outputSchema={}))
        self.assertIsNone(self.turn(link, "[manual] xhigh"))
        self.assertIsNone(self.turn(link, "/status"))
        raw = b'{"id":3,"method":"turn/start","params":{"threadId":"t1","clientUserMessageId":null,"turnTrigger":null}}'
        self.assertEqual(link.outgoing(raw), raw)

    def test_judge_conversation_never_reaches_the_screen(self):
        link = self.link(classifier=dict(type="own"))
        shown = []

        def server(raw):
            data = json.loads(raw)
            self.sent.append(data)
            replies = {"thread/start": [dict(method="thread/started", params=dict(thread=dict(
                           id="judge", ephemeral=True, cwd=link._cwd()))),
                           dict(id=data["id"], result=dict(thread=dict(id="judge")))],
                       "turn/start": [dict(id=data["id"], result={}),
                           dict(id=9, method="item/commandExecution/requestApproval", params=dict(threadId="judge")),
                           dict(method="item/completed", params=dict(threadId="judge", item=dict(
                               type="agentMessage", text='{"level":4}'))),
                           dict(method="turn/completed", params=dict(threadId="judge", turn={}))]}
            for reply in replies.get(data.get("method"), []):
                shown.append(link.incoming(json.dumps(reply).encode()))

        link.send = server
        self.assertEqual(link.settings["classifier"]["ask"]("system", "question", 5), "4")
        self.assertEqual([s for s in shown if s is not None], [])
        start = self.sent[0]["params"]
        self.assertEqual((start["model"], start["ephemeral"], start["sandbox"]), ("gpt-6-luna", True, "read-only"))
        self.assertIn("error", next(d for d in self.sent if d.get("id") == 9))
        self.assertEqual(self.sent[-1]["method"], "thread/unsubscribe")
        # 使用者自己的對話照樣看得到。
        other = b'{"method":"turn/completed","params":{"threadId":"t1","turn":{}}}'
        self.assertEqual(link.incoming(other), other)

    def test_missing_codex_is_explained(self):
        with mock.patch("shutil.which", return_value=None), mock.patch("sys.stderr", io.StringIO()) as err:
            self.assertEqual(codex.run([]), 1)
        self.assertIn("找不到 codex", err.getvalue())


if __name__ == "__main__":
    unittest.main()
