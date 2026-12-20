"""安裝器全程使用暫存路徑與替代的設定服務。"""

import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.orca import platforms, setup


class SetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "example space" / "codex"
        self.args = argparse.Namespace(
            workspace=[self.home],
            agent="codex",
            executable=sys.executable,
            client=Path(__file__),
            action="plan",
        )
        self.state = "disconnected"
        for change in (
            patch.object(setup, "BASE", self.root.parent),
            patch.object(setup, "sync", side_effect=self.sync),
            patch.object(Path, "home", return_value=self.home),
        ):
            change.start()
            self.addCleanup(change.stop)

    def sync(self, args, config, action):
        if action == "install":
            self.state = "connected"
        if action == "remove":
            self.state = "disconnected"
        return self.state

    def command(self, action):
        self.args.action = action
        with redirect_stdout(io.StringIO()):
            setup.run(self.args)

    def test_cycle(self):
        self.command("plan")
        self.assertFalse(self.root.exists())
        self.command("install")
        self.assertEqual("connected", self.state)
        self.command("off")
        self.assertTrue((self.root / "off").exists())
        with self.assertRaises(ValueError):
            self.command("clean")
        self.command("on")
        self.assertFalse((self.root / "off").exists())
        self.command("remove")
        self.assertEqual("disconnected", self.state)
        other = self.root / "extra"
        other.touch()
        with self.assertRaises(ValueError):
            self.command("clean")
        self.assertTrue(other.exists())
        other.unlink()
        with patch.object(Path, "unlink", side_effect=PermissionError):
            with self.assertRaisesRegex(ValueError, "舊分頁"):
                self.command("clean")
        self.assertTrue((self.root / "config.json").exists())
        self.assertTrue((self.root / "router.pyz").exists())
        self.command("clean")
        self.assertFalse(self.root.exists())

    def test_existing_command(self):
        self.state = "connected"
        with self.assertRaises(ValueError):
            self.command("install")
        self.assertFalse(self.root.exists())

    def test_passthrough(self):
        self.command("install")
        config = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["workspaces"], [str(self.home)])
        # 對於普通命令，只需要啟動指定的執行檔。
        values = ["", "引號與 空白", "a&b|%PATH%", '引號"與反斜線\\', '\\"', "尾端 \\"]
        proc = subprocess.run(
            [
                str(platforms.launcher(self.root, "codex")),
                "-I",
                "-X",
                "utf8",
                "-c",
                "import json,sys\nprint(json.dumps([sys.stdin.read(),*sys.argv[1:]]))\nprint('test',file=sys.stderr)\nsys.exit(23)",
                *values,
            ],
            input="中文測試\n",
            encoding="utf-8",
            text=True,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(proc.returncode, 23, proc.stderr)
        self.assertTrue(proc.stdout, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), ["中文測試\n", *values])
        self.assertEqual(proc.stderr.strip(), "test")

    def test_windows_npm(self):
        shim = self.home / "codex.cmd"
        package = self.home / "node_modules/@openai/codex"
        package.mkdir(parents=True)
        entry = package / "index.js"
        entry.touch()
        metadata = package / "package.json"
        metadata.write_text(
            json.dumps({"name": "@openai/codex", "bin": {"codex": "index.js"}})
        )
        with patch.object(platforms.shutil, "which", return_value="node.exe"):
            self.assertEqual(
                platforms.windows_command(shim, "codex"), ["node.exe", str(entry)]
            )
        metadata.write_text(json.dumps({"name": "other", "bin": "index.js"}))
        with self.assertRaises(ValueError):
            platforms.windows_command(shim, "codex")

    def test_profile(self):
        with patch.dict(platforms.os.environ, {"ORCA_USER_DATA_PATH": str(self.home)}):
            self.assertEqual(platforms.profile(), self.home)
