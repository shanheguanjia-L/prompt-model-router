"""不修改 v1 測試檔內容，只調整搬移後的路徑；全部原始測試均執行。"""
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import network_guard
network_guard.install()


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for filename in ("test_classify.py", "test_hook.py"):
        path = Path(__file__).parent / "original" / filename
        name = "v1_original_" + path.stem
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.ROOT = ROOT
        module.SCRIPTS_DIR = ROOT / "scripts"
        sys.path.insert(0, str(module.SCRIPTS_DIR))
        suite.addTests(loader.loadTestsFromModule(module))
    return suite
