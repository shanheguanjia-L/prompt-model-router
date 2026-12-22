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
    # 後面的參數原樣交給官方程式，不由這裡解讀。
    if arguments and arguments[0] == "codex":
        from .codex import run
        return run(arguments[1:])
    if arguments and arguments[0] == "gemini":
        from .gemini import run
        return run(arguments[1:])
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
    commands.add_parser("route", help="從標準輸入讀 JSON，回傳難度、檔位與模型")
    configure = commands.add_parser("config", help="顯示目前設定")
    configure.add_argument("--init", action="store_true", help="建立設定檔，不覆蓋既有檔案")
    configure.add_argument("--test", action="store_true", help="實際呼叫一次分級器，確認接得上")
    examine = commands.add_parser("exam", help="用標好的題目考目前設定的分級器")
    examine.add_argument("cases")
    examine.add_argument("--workers", type=int, default=4)
    commands.add_parser("codex", help="照常用 Codex，每題自動調推理等級。後面可接 codex 自己的參數")
    commands.add_parser("gemini", help="用 Gemini，每題自動調推理等級")
    switch = commands.add_parser("switch", help="自動換模型的開關，預設關")
    switch.add_argument("state", choices=("on", "off"))
    gateway = commands.add_parser("serve", help="啟動本機轉接服務，模型填 auto 就逐題分流")
    gateway.add_argument("--port", type=int)
    simple = commands.add_parser("setup", help="一行填好轉接服務要用的模型")
    for level in LEVELS:
        simple.add_argument("--" + level, metavar="模型名稱")
    simple.add_argument("--upstream", metavar="網址")
    starting = commands.add_parser("autostart", help="轉接服務開機自動啟動")
    starting.add_argument("state", choices=("on", "off"))
    commands.add_parser("check", help="用白話檢查轉接服務是否正常")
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
        if args.command == "setup":
            from . import easy
            _dump(easy.setup({level: getattr(args, level) for level in LEVELS}, args.upstream))
            return 0
        if args.command == "switch":
            from . import easy
            _dump(easy.switch(args.state == "on"))
            return 0
        if args.command == "autostart":
            import subprocess
            from . import easy
            try:
                _dump(easy.autostart(args.state == "on"))
            except subprocess.CalledProcessError as error:
                print("無法設定自動啟動：" + (error.stderr or b"").decode(errors="replace")[:300], file=sys.stderr)
                return 1
            return 0
        if args.command == "check":
            from . import easy
            ok, lines = easy.check()
            print("\n".join(lines))
            return 0 if ok else 1
        if args.command == "serve":
            from . import config, serve
            return serve.run(config.load(), args.port)
        if args.command in ("route", "config", "exam"):
            from . import config
            if args.command == "config":
                if args.init:
                    file = config.path()
                    file.parent.mkdir(parents=True, exist_ok=True)
                    with open(file, "x", encoding="utf-8") as stream:
                        value = config.defaults()
                        # 不寫死分級器，pmr codex 與 pmr gemini 才會用各自的小模型。
                        del value["classifier"]
                        import locale
                        import os
                        tag = os.environ.get("LC_ALL") or os.environ.get("LANG") or locale.getlocale()[0] or ""
                        if not tag.lower().startswith(("zh", "chinese")):
                            value["language"] = "en"
                        json.dump(value, stream, ensure_ascii=False, indent=2)
                value = config.load()
                if args.test:
                    from .classifier import classify
                    used = value["classifier"]
                    answer = classify("What is 2 + 2?", used) if used.get("type") not in ("rules", "own") else None
                    ok = used.get("type") in ("rules", "own") or answer is not None
                    _dump(dict(classifier=used.get("type"), answer=answer, ok=ok))
                    return 0 if ok else 1
                _dump(dict(path=str(config.path()), settings=value))
                return 0
            from .route import exam, read_cases, route
            if args.command == "route":
                request = json.loads(sys.stdin.read(2_000_000))
                if not isinstance(request, dict):
                    raise ValueError("需要 JSON 物件")
                _dump(route(request, config.load()))
            else:
                _dump(exam(read_cases(args.cases), config.load(), args.workers))
            return 0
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
