"""指令列入口。"""
from __future__ import annotations

import argparse
import json
import sys

from . import __version__


def _dump(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def main(argv=None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    # Hook 的載入及讀取錯誤均由自己的邊界安靜放行。
    if arguments and arguments[0] == "hook":
        try:
            from .hook import main as run_hook
            return run_hook(arguments[1:])
        except Exception:
            return 0
    from . import evaluate
    from .core import format_human
    from .i18n import translate
    from .registry import load_registry, resolve_model
    parser = argparse.ArgumentParser(prog="pmr", description=translate("en", "cli_description"))
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    classify = commands.add_parser("classify")
    classify.add_argument("prompt", nargs="*")
    classify.add_argument("--stdin", action="store_true")
    classify.add_argument("--json", action="store_true")
    classify.add_argument("--current-model")
    classify.add_argument("--lang", choices=("auto", "en", "zh-TW", "zh-CN", "ja"), default="auto")
    classify.add_argument("--domain", choices=("auto", "coding", "writing", "analysis", "business_legal", "product_design", "general"), default="auto")
    classify.add_argument("--registry")
    classify.add_argument("--vendors")
    from .effort import LEVELS, choose_effort
    effort = commands.add_parser("effort", help="離線預覽推理等級")
    effort.add_argument("prompt", nargs="*")
    effort.add_argument("--stdin", action="store_true")
    effort.add_argument("--previous", choices=LEVELS)
    effort.add_argument("--supported", default=",".join(LEVELS), help="逗號分隔，空字串代表不支援")
    effort.add_argument("--json", action="store_true")
    commands.add_parser("hook")
    models = commands.add_parser("models")
    model_commands = models.add_subparsers(dest="model_command", required=True)
    listing = model_commands.add_parser("list")
    listing.add_argument("--json", action="store_true")
    listing.add_argument("--registry")
    resolving = model_commands.add_parser("resolve")
    resolving.add_argument("name")
    resolving.add_argument("--explain", action="store_true")
    resolving.add_argument("--json", action="store_true")
    resolving.add_argument("--registry")
    evaluation = commands.add_parser("eval")
    evaluation.add_argument("--golden", default="tests/golden")
    evaluation.add_argument("--report")
    evaluation.add_argument("--stats", action="store_true")
    evaluation.add_argument("--fail-under")
    args = parser.parse_args(arguments)
    try:
        if args.command == "effort":
            from dataclasses import asdict
            if args.prompt and args.stdin:
                parser.error("請選擇參數或標準輸入其中一種")
            if not args.prompt and not args.stdin and sys.stdin.isatty():
                parser.error("請提供提示詞")
            prompt = " ".join(args.prompt) if args.prompt else sys.stdin.read(240001)
            allowed = [value.strip() for value in args.supported.split(",") if value.strip()]
            if any(level not in LEVELS for level in allowed):
                parser.error("未知的推理檔位")
            choice = choose_effort(prompt, previous=args.previous, supported=allowed)
            _dump(asdict(choice)) if args.json else print(choice.selected or "keep")
            return 0
        if args.command == "classify":
            if args.stdin:
                prompt = sys.stdin.read()
            elif args.prompt:
                prompt = " ".join(args.prompt)
            elif not sys.stdin.isatty():
                prompt = sys.stdin.read()
            else:
                parser.error(translate(args.lang if args.lang != "auto" else "en", "cli_missing_prompt"))
            value = evaluate(prompt, current_model=args.current_model, lang=args.lang, domain=args.domain,
                             registry=args.registry, vendors=args.vendors).to_dict()
            _dump(value) if args.json else print(format_human(value))
            return 0
        if args.command == "models":
            entries = load_registry(args.registry)
            if args.model_command == "list":
                _dump(entries)
            else:
                _dump(resolve_model(args.name, entries))
            return 0
        if args.command == "eval":
            from .evaluation import run_evaluation
            result = run_evaluation(args.golden, report=args.report, stats=args.stats, fail_under=args.fail_under)
            _dump({key: value for key, value in result.items() if key != "cases"})
            return 0 if result["passed"] else 1
    except (ValueError, OSError) as error:
        parser.error(str(error))
    return 2
