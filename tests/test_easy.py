import json
import os
import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prompt_model_router import easy


class EasyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "sub/auto.json"
        patch = mock.patch.dict(os.environ, {"PMR_CONFIG": str(self.file)})
        patch.start()
        self.addCleanup(patch.stop)

    def test_setup_keeps_other_settings_and_backs_up(self):
        self.assertIsNone(easy.setup(dict(low="a", high="b"))["backup"])
        value = json.loads(self.file.read_text())
        self.file.write_text(json.dumps({**value, "language": "en"}))
        saved = easy.setup(dict(low="c", high="d"), "https://example.com/v1")
        value = json.loads(self.file.read_text())
        self.assertEqual((value["language"], value["serve"]["levels"]), ("en", dict(low="c", high="d")))
        self.assertEqual(json.loads(Path(saved["backup"]).read_text())["serve"]["levels"]["low"], "a")

    def test_bad_input_leaves_the_file_alone(self):
        easy.setup(dict(low="a"))
        before = self.file.read_text()
        for names, upstream in (({}, None), (dict(low="a"), "ftp://x")):
            with self.assertRaises(ValueError):
                easy.setup(names, upstream)
        self.assertEqual(self.file.read_text(), before)

    def test_check_explains_each_problem(self):
        self.assertIn("設定還沒完成", easy.check()[1][-1])
        easy.setup(dict(low="a", high="b"))
        levels = dict(low="a", medium="a", high="b", xhigh="b")
        cases = [(None, False, "沒有在執行"),
                 (dict(levels={}, last=None), False, "還在用舊的"),
                 (dict(levels=levels, last=None), True, "還沒收到"),
                 (dict(levels=levels, last=dict(code=401, level="low", model="a")), False, "金鑰不對"),
                 (dict(levels=levels, last=dict(code=200, level="low", model="a")), True, "成功")]
        for state, ok, words in cases:
            with mock.patch.object(easy, "_get", return_value=state):
                result = easy.check()
            self.assertEqual(result[0], ok)
            self.assertIn(words, result[1][-1])

    def test_autostart_refuses_keys_it_cannot_read(self):
        with mock.patch.dict(os.environ, {"MY_KEY": "x"}):
            self.file.parent.mkdir(parents=True)
            self.file.write_text(json.dumps(dict(serve=dict(levels=dict(low="a"), api_key_env="MY_KEY"))))
            with mock.patch("subprocess.run", side_effect=AssertionError), self.assertRaisesRegex(ValueError, "MY_KEY"):
                easy.autostart(True)

    def test_autostart_is_not_done_until_the_service_answers(self):
        easy.setup(dict(low="a"))
        home = self.file.parent
        for state, works in ((None, False), (dict(last=None), True)):
            with mock.patch.object(easy.Path, "home", return_value=home), mock.patch.object(easy.time, "sleep"), \
                    mock.patch("subprocess.run"), mock.patch.object(easy, "_stop"), \
                    mock.patch.object(easy.sys, "platform", "linux"), mock.patch.object(easy, "_get", return_value=state):
                if works:
                    self.assertTrue(easy.autostart(True)["running"])
                    self.assertIn(str(self.file), easy.autostart_file("linux", home).read_text())
                else:
                    with self.assertRaisesRegex(ValueError, "沒有起來"):
                        easy.autostart(True)

    def test_autostart_files(self):
        command = ["/a b/python", "/x&y/pmr.pyz", "serve"]
        plist = plistlib.loads(easy.autostart_text("darwin", command, "/c/auto.json").encode())
        self.assertEqual(plist["ProgramArguments"], command)
        self.assertEqual(plist["EnvironmentVariables"]["PMR_CONFIG"], "/c/auto.json")
        self.assertIn('"/a b/python" "/x&y/pmr.pyz" "serve"', easy.autostart_text("linux", command))
        self.assertIn('""/a b/python"" /x&y/pmr.pyz serve", 0', easy.autostart_text("win32", command))


if __name__ == "__main__":
    unittest.main()
