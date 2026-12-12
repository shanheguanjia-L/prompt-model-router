#!/usr/bin/env python3
"""相容入口；套件載入失敗時仍以成功狀態安靜結束。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def handle_payload(*args, **kwargs):
    try:
        from prompt_model_router.hook import handle_payload as handle
        return handle(*args, **kwargs)
    except Exception:
        data = args[0] if args else None
        return "{}" if isinstance(data, dict) and (data.get("hookEventName") == "PreInvocation" or "lastUserInput" in data) else ""


def detect_claude_model(data):
    from prompt_model_router.hook import detect_current_model
    return detect_current_model(data)


def main(argv=None):
    try:
        from prompt_model_router.hook import main as run
        return run(argv)
    except Exception:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
