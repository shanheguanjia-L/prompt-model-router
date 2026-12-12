"""以獨立子行程重跑 Hook 模糊測試並保存冷啟動證據。"""
import argparse
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=1000)
    parser.add_argument("--report", default="out/hook_checks.json")
    args = parser.parse_args(argv)
    if args.samples < 20:
        parser.error("樣本數不得少於 20")
    rng = random.Random(20261212)
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "tests/offline") + os.pathsep + str(ROOT / "src")}
    valid = json.dumps({"prompt": "Find an intermittent deadlock race condition that cannot be reproduced locally.", "model": "claude-sonnet-5-5"}).encode()
    fixed = [b"", b"{", b"[", b"null", b"true", b"1", b'"text"', b"\xff\xfe\x80", b"[" * 4000, b"x" * 1_100_000, valid]
    failures, elapsed_times, task_times = [], [], []
    for index in range(args.samples):
        raw = fixed[index % len(fixed)] if index % 3 else rng.randbytes(rng.randrange(0, 1000))
        start = time.perf_counter()
        run = subprocess.run([sys.executable, str(ROOT / "scripts/hook.py")], input=raw, capture_output=True, env=environment)
        elapsed = (time.perf_counter() - start) * 1000
        elapsed_times.append(elapsed)
        output = run.stdout.strip()
        valid_output = True
        if output:
            try:
                valid_output = isinstance(json.loads(output), dict)
            except (ValueError, UnicodeError):
                valid_output = False
        if run.returncode or not valid_output or b"Traceback" in output:
            failures.append({"index": index, "returncode": run.returncode, "valid_json": valid_output})
        if raw == valid:
            task_times.append(elapsed)
        if (index + 1) % 250 == 0:
            print(f"已完成 {index + 1} 次 Hook 子行程", flush=True)
    def p95(values):
        return round(sorted(values)[int(.95 * (len(values) - 1))], 3)
    report = {"source": "synthetic", "subprocess_samples": args.samples,
              "nonzero_exit": sum(bool(row["returncode"]) for row in failures),
              "failures": failures, "stdout_valid_rate": (args.samples - len(failures)) / args.samples,
              "network_allowed": False, "cold_start_all_p95_ms": p95(elapsed_times),
              "cold_start_task_samples": len(task_times), "cold_start_task_p95_ms": p95(task_times),
              "cold_start_task_max_ms": round(max(task_times), 3)}
    target = Path(args.report)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return int(bool(failures) or report["cold_start_task_p95_ms"] >= 250)


if __name__ == "__main__":
    raise SystemExit(main())
