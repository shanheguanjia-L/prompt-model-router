"""以標準函式庫量測兩平台 Hook 大輸入 p99，完整保留每次延遲。"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import html
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def hardware():
    result = {"os": platform.platform(), "architecture": platform.machine(),
              "python": sys.version, "python_executable": Path(sys.executable).name,
              "logical_cpus": os.cpu_count()}
    if sys.platform == "darwin":
        for key in ("hw.model", "machdep.cpu.brand_string", "hw.memsize"):
            process = subprocess.run(["sysctl", "-n", key], capture_output=True, text=True)
            result[key] = process.stdout.strip() if process.returncode == 0 else "無法讀取"
    else:
        result["processor"] = platform.processor() or "未提供"
    return result


def summarize(samples):
    ordered = sorted(samples)
    return {"samples": len(samples), "p50_ms": statistics.median(samples),
            "p95_ms": ordered[math.ceil(.95 * len(samples)) - 1],
            "p99_ms": ordered[math.ceil(.99 * len(samples)) - 1],
            "max_ms": max(samples), "raw_ms": samples}


def make_payload(hook_platform, scenario):
    text = ("```text\n" * 7000)[:50000]
    if hook_platform == "claude":
        payload = {"hook_event_name": "UserPromptSubmit", "prompt": text, "model": "claude-sonnet"}
        prompt_key = "prompt"
    else:
        payload = {"hookEventName": "PreInvocation", "lastUserInput": text, "modelName": "claude-sonnet"}
        prompt_key = "lastUserInput"
    if scenario == "1MiB_json_stdin":
        payload[prompt_key] = ""
        overhead = len(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        payload[prompt_key] = "a" * (1048576 - overhead)
    wire = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return payload, prompt_key, wire


def render(report):
    def escape(value):
        return html.escape(str(value))
    rows = []
    for item in report["measurements"]:
        stats = item["latency"]
        values = (item["hook_platform"], item["scenario"], item["includes_process_startup"],
                  item["prompt_characters"], item["json_stdin_bytes"], stats["samples"],
                  round(stats["p50_ms"], 3), round(stats["p95_ms"], 3), round(stats["p99_ms"], 3),
                  round(stats["max_ms"], 3), item["silent_outputs"])
        rows.append("<tr>" + "".join("<td>" + escape(value) + "</td>" for value in values) + "</tr>")
    headers = ("Hook 平台", "輸入", "含啟動", "提示詞字元", "JSON bytes", "樣本數", "p50 ms", "p95 ms", "p99 ms", "最大 ms", "靜默次數")
    return ('<!doctype html><html lang="zh-TW"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Hook 大輸入延遲</title><style>body{font:16px system-ui;max-width:1250px;margin:32px auto;padding:0 20px;color:#18212a}table{border-collapse:collapse;width:100%}th,td{border:1px solid #cad1d8;padding:9px;text-align:left}th{background:#edf1f4}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>'
            '<h1>Hook 大輸入延遲實測</h1><p>' + escape(report["generated_at"]) + '</p><p>' + escape(report["method"]) + '</p>'
            '<p>' + escape(report["interpretation"]) + '</p><pre>' + escape(json.dumps(report["hardware"], ensure_ascii=False, indent=2)) + '</pre>'
            '<table><tr>' + ''.join('<th>' + escape(key) + '</th>' for key in headers) + '</tr>' + ''.join(rows) + '</table>'
            '<p>產生命令：' + escape(report.get('reproduction_command', '')) + '</p><p>' + escape(report.get('source_note', '')) + '</p><p>' + escape(report.get('hardware_limitation', '')) + '</p><p>完整個別樣本、輸入雜湊及正式來源雜湊保留於同名 JSON。</p></html>\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--report", type=Path, default=ROOT / "docs/acceptance/hook-large-input-latency.json")
    args = parser.parse_args()
    if args.samples < 100:
        parser.error("p99 至少需要 100 次樣本；本工具不接受更少樣本")
    sys.path.insert(0, str(ROOT / "src"))
    from prompt_model_router.hook import DEFAULT_OFF_FILE, MAX_PAYLOAD, handle_payload
    if DEFAULT_OFF_FILE.exists():
        raise SystemExit("Hook 關閉開關存在，拒絕將略過分類的結果當成延遲證據")
    report = {"generated_at": datetime.now(timezone.utc).isoformat(), "hardware": hardware(),
              "method": "每個尺寸、平台與模式各獨立量測；perf_counter_ns；nearest-rank p99=排序後第 ceil(0.99*n) 筆。行程內先暖機一次；冷啟動每次建立全新 Python 子行程並包含啟動、stdin、解析、分類與退出。",
              "interpretation": "5 萬字元使用大量 Markdown fence 行；1 MiB 指完整 ASCII JSON stdin 的 1,048,576 bytes。超出 Hook 輸入上限時會失敗放行；該延遲衡量上限防護，不能當成 1 MiB 分類效能。",
              "max_payload": MAX_PAYLOAD, "reproduction_command": "python3 tools/audit_hook_latency.py --samples 100 --report docs/acceptance/hook-large-input-latency.json", "measurements": []}
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    with tempfile.TemporaryDirectory(prefix="pmr-hook-latency-") as directory:
        folder = Path(directory)
        for hook_platform in ("claude", "antigravity"):
            for scenario in ("50000_character_fence_burst", "1MiB_json_stdin"):
                payload, prompt_key, wire = make_payload(hook_platform, scenario)
                for cold in (False, True):
                    samples, silent = [], 0
                    if not cold:
                        handle_payload(payload, state_dir=folder / "state", off_file=folder / "off", platform=hook_platform)
                    for _ in range(args.samples):
                        start = time.perf_counter_ns()
                        if cold:
                            process = subprocess.run([sys.executable, "-m", "prompt_model_router", "hook", "--platform", hook_platform],
                                                     cwd=ROOT, env=environment, input=wire, capture_output=True, check=True)
                            output = process.stdout.decode("utf-8").strip()
                            if process.stderr:
                                raise RuntimeError(process.stderr.decode("utf-8", errors="replace"))
                        else:
                            output = handle_payload(payload, state_dir=folder / "state", off_file=folder / "off", platform=hook_platform)
                        samples.append((time.perf_counter_ns() - start) / 1_000_000)
                        silent += output in ("", "{}")
                    record = {"hook_platform": hook_platform, "scenario": scenario,
                              "includes_process_startup": cold, "prompt_characters": len(payload[prompt_key]),
                              "json_stdin_bytes": len(wire), "payload_sha256": hashlib.sha256(wire).hexdigest(),
                              "prompt_exceeds_limit": len(payload[prompt_key]) > MAX_PAYLOAD,
                              "json_exceeds_limit": len(wire) > MAX_PAYLOAD,
                              "silent_outputs": silent, "latency": summarize(samples)}
                    report["measurements"].append(record)
                    print(json.dumps({"platform": hook_platform, "scenario": scenario, "cold": cold,
                                      "p99_ms": record["latency"]["p99_ms"], "samples": args.samples}), flush=True)
    report["source_sha256"] = {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                               for path in sorted((ROOT / "src").rglob("*"))
                               if path.is_file() and path.suffix in (".py", ".json")}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.report.with_suffix(".html").write_text(render(report), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
