#!/usr/bin/env python3
"""保留 v1 呼叫方式，預設輸出繁體中文。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def evaluate_prompt(prompt, current_model=None):
    from prompt_model_router import evaluate
    return evaluate(prompt, current_model=current_model, lang="zh-TW").to_dict()


def parse_model_tier(model_name):
    from prompt_model_router import resolve_model
    return resolve_model(model_name)["tier"]


def estimate_tokens(text):
    from prompt_model_router.core import estimate_tokens as estimate
    return estimate(text)


def format_human(result):
    from prompt_model_router.core import format_human as format_result
    return format_result(result)


def main(argv=None):
    from prompt_model_router.cli import main as run
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--lang" not in arguments:
        arguments.extend(["--lang", "zh-TW"])
    return run(["classify", *arguments])


if __name__ == "__main__":
    raise SystemExit(main())
