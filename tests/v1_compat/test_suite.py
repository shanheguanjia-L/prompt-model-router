"""不修改 v1 測試檔內容，只調整搬移後的路徑及一項已記錄豁免。"""
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]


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
        if filename == "test_hook.py":
            cls = module.TestRouterHook
            method = "test_turn1_unknown_model_still_guards_high_stakes_and_l4"
            setattr(cls, method, unittest.skip("V1-D02：v2 對未知模型採安靜優先，詳見 WAIVERS.md")(getattr(cls, method)))
        suite.addTests(loader.loadTestsFromModule(module))
    return suite
