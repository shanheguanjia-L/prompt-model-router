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

from scripts.orca import setup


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
            patch.object(setup.sys, "platform", "linux"),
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
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(self.root / "router.pyz"),
                "-c",
                "print(7)",
            ],
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "7")
