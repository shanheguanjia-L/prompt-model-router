"""可重現的 E-P0-08、評測隔離、語系邊界與 v1 原檔稽核；不讀保留題。"""
from __future__ import annotations

import argparse
import ast
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "e77a98f"
HOLDOUT_NAME = "holdout_audit_60.json"
CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
ENGLISH_RUN = re.compile(r"[A-Za-z]+(?:[ \t\r\n]+[A-Za-z]+){2,}")
CASE_ID = re.compile(r"(?:ADV-|floor-|COL-|negative-)[A-Za-z0-9_-]*")
PROMPT_KEYS = {"prompt", "user_prompt", "userPrompt", "lastUserInput"}
DECISION_KEYS = ("level", "score", "dimensions", "escalations", "domain",
                 "domain_confidence", "secondary_domains", "intent", "input_lang",
                 "semantic_check_needed", "token_estimate", "warnings")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def fragments(text, kind):
    """中文只收連續八字；英文只收連續三詞，大小寫與空白正規化。"""
    if kind == "chinese_8":
        for match in CJK.finditer(text):
            run = match.group()
            for offset in range(len(run) - 7):
                yield run[offset:offset + 8], match.start() + offset
    else:
        for match in ENGLISH_RUN.finditer(text):
            words = list(re.finditer(r"[A-Za-z]+", match.group()))
            for index in range(len(words) - 2):
                phrase = " ".join(word.group().lower() for word in words[index:index + 3])
                yield phrase, match.start() + words[index].start()


def fixture_prompts(root):
    """題源只讀既有結構化 tests 資料；獨立保留題一律排除。"""
    prompts = []
    sources = {}

    def visit(value, path, location, inherited_id=""):
        if isinstance(value, dict):
            identity = str(value.get("id", inherited_id or location))
            for key, item in value.items():
                if key in PROMPT_KEYS and isinstance(item, str):
                    prompts.append({"source": path.relative_to(root).as_posix(),
                                    "id": identity, "location": location + "." + key,
                                    "prompt": item})
                else:
                    visit(item, path, location + "." + key, identity)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                visit(item, path, location + "[" + str(index) + "]", inherited_id)

    for path in sorted((root / "tests").rglob("*")):
        if path.suffix not in (".json", ".jsonl") or path.name == HOLDOUT_NAME:
            continue
        data = path.read_bytes()
        sources[path.relative_to(root).as_posix()] = sha256(data)
        if path.suffix == ".jsonl":
            for line, content in enumerate(data.decode("utf-8").splitlines(), 1):
                if content.strip():
                    visit(json.loads(content), path, "line:" + str(line))
        else:
            visit(json.loads(data), path, "$")
    return prompts, sources


def overlap_audit(root, prompts):
    indexes = {kind: defaultdict(set) for kind in ("chinese_8", "english_3_words")}
    for case in prompts:
        identity = case["source"] + ":" + case["id"]
        for kind, index in indexes.items():
            for fragment, _ in fragments(case["prompt"], kind):
                index[fragment].add(identity)
    matches = {kind: [] for kind in indexes}
    ids, sources = [], {}
    for path in sorted((root / "src").rglob("*")):
        if not path.is_file() or path.suffix not in (".py", ".json"):
            continue
        relative = path.relative_to(root).as_posix()
        data = path.read_bytes()
        sources[relative] = sha256(data)
        content = data.decode("utf-8")
        for kind, index in indexes.items():
            seen = set()
            for fragment, offset in fragments(content, kind):
                if fragment in index and fragment not in seen:
                    matches[kind].append({"file": relative,
                                          "line": content.count("\n", 0, offset) + 1,
                                          "fragment": fragment,
                                          "cases": sorted(index[fragment])})
                    seen.add(fragment)
        for match in CASE_ID.finditer(content):
            ids.append({"file": relative, "line": content.count("\n", 0, match.start()) + 1,
                        "literal": match.group()})
    return {"policy": "原文重疊全部列出，無白名單；命中不自動等於背題。",
            "scope": "src 全部 .py 與 .json，包含 data/** 與 i18n/**，無路徑排除。",
            "english_policy": "連續 ASCII 字母詞，以空白分隔；逐一三詞窗口，大小寫與空白正規化。",
            "chinese_policy": "連續 CJK Unified Ideographs 八字窗口，不跨標點或空白。",
            "source_file_count": len(sources), "source_sha256": sources,
            "chinese_8": matches["chinese_8"], "english_3_words": matches["english_3_words"],
            "case_id_literals": ids,
            "strict_zero_overlap": not any(matches.values()) and not ids}


def import_audit(root, sample):
    """同時檢查靜態依賴閉包與乾淨子行程中的實際匯入。"""
    package = root / "src/prompt_model_router"
    graph = {}
    i18n_calls = []
    for path in sorted(package.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        dependencies = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level:
                if node.module:
                    dependencies.add(node.module.split(".")[0])
                else:
                    dependencies.update(alias.name for alias in node.names
                                        if (package / (alias.name + ".py")).exists())
            elif isinstance(node, ast.Import):
                dependencies.update(alias.name.split(".")[1] for alias in node.names
                                    if alias.name.startswith("prompt_model_router."))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "translate":
                i18n_calls.append({"file": str(path.relative_to(root)), "line": node.lineno,
                                   "call": ast.unparse(node)})
        graph[path.stem] = sorted(dependencies)
    closure, todo = set(), ["__init__", "core"]
    while todo:
        name = todo.pop()
        if name in closure:
            continue
        closure.add(name)
        todo.extend(graph.get(name, []))
    script = """import builtins,contextlib,io,json,os,sys
reads=[]
def track(original):
    def wrapped(file,*args,**kwargs):
        if isinstance(file,(str,bytes,os.PathLike)):
            reads.append(os.fsdecode(os.path.abspath(file)))
        return original(file,*args,**kwargs)
    return wrapped
builtins.open=track(builtins.open)
io.open=track(io.open)
prompt=sys.stdin.read()
if sys.argv[1]=='sdk':
    from prompt_model_router import evaluate
    evaluate(prompt)
else:
    from prompt_model_router.cli import main
    with contextlib.redirect_stdout(io.StringIO()):
        main(['classify',prompt,'--json'])
print(json.dumps({'evaluation_imported': 'prompt_model_router.evaluation' in sys.modules,
                  'fixture_reads': sorted(set(p for p in reads if '/tests/' in p)),
                  'loaded_package_modules': sorted(k for k in sys.modules if k.startswith('prompt_model_router'))}))
"""
    environment = {**os.environ, "PYTHONPATH": str(root / "src")}
    observed = {}
    for mode in ("sdk", "cli"):
        process = subprocess.run([sys.executable, "-c", script, mode], input=sample, text=True,
                                 capture_output=True, env=environment, cwd=root, check=True)
        observed[mode] = json.loads(process.stdout)
    return {"static_import_edges": graph, "evaluate_dependency_closure": sorted(closure),
            "runtime": observed,
            "evaluation_isolated": "evaluation" not in closure and all(not item["evaluation_imported"] for item in observed.values()),
            "fixtures_not_read": all(not item["fixture_reads"] for item in observed.values()),
            "p1_tradeoff": "evaluation.py 保留於安裝套件，供 pmr eval 命令使用；一般 SDK evaluate 與 CLI classify 延遲匯入隔離，且實測未讀 tests fixture。",
            "translation_calls_for_manual_review": i18n_calls}


def locale_audit(root, prompts):
    """同一既有題目指定四語，機器判定欄位必須完全一致。"""
    sys.path.insert(0, str(root / "src"))
    from prompt_model_router import evaluate
    unique = list(dict.fromkeys(case["prompt"] for case in prompts))
    differences = []
    for index, prompt in enumerate(unique):
        outputs = {lang: evaluate(prompt, lang=lang).to_dict()
                   for lang in ("en", "zh-TW", "zh-CN", "ja")}
        baseline = outputs["en"]
        for lang, result in outputs.items():
            keys = [key for key in DECISION_KEYS if baseline.get(key) != result.get(key)]
            if keys:
                differences.append({"sample_index": index, "language": lang, "keys": keys})
    return {"unique_existing_prompts": len(unique), "evaluations": len(unique) * 4,
            "decision_keys": list(DECISION_KEYS), "differences": differences,
            "output_locale_does_not_change_decisions": not differences,
            "limit": "動態不變性驗證，加上 translate 呼叫位置供人工複核；不宣稱對任意未見輸入作形式化證明。"}


def v1_audit(root):
    records = []
    for name in ("test_classify.py", "test_hook.py"):
        original = subprocess.run(["git", "show", BASELINE + ":tests/" + name],
                                  cwd=root, check=True, capture_output=True).stdout
        path = root / "tests/v1_compat/original" / name
        current = path.read_bytes()
        records.append({"baseline": BASELINE + ":tests/" + name,
                        "preserved": str(path.relative_to(root)),
                        "baseline_bytes": len(original), "preserved_bytes": len(current),
                        "baseline_sha256": sha256(original), "preserved_sha256": sha256(current),
                        "identical_bytes": original == current})
    return {"files": records, "all_identical_bytes": all(row["identical_bytes"] for row in records),
            "waiver_document": "tests/v1_compat/WAIVERS.md",
            "limit": "逐位元組比較原檔；不把載入器豁免當成未修改的執行結果。"}


def render_html(report):
    def escape(value):
        return html.escape(str(value))
    def table(rows, keys):
        head = "".join("<th>" + escape(key) + "</th>" for key in keys)
        body = "".join("<tr>" + "".join("<td>" + escape(row.get(key, "")) + "</td>" for key in keys) + "</tr>" for row in rows)
        return "<table><thead><tr>" + head + "</tr></thead><tbody>" + body + "</tbody></table>"
    related = report.get("holdout_comparison")
    overlap = report["e_p0_08"]
    text = ['<!doctype html><html lang="zh-TW"><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width,initial-scale=1"><title>獨立邊界稽核</title>',
            '<style>body{font:16px system-ui;max-width:1200px;margin:32px auto;padding:0 20px;color:#18212a}table{border-collapse:collapse;width:100%;margin:16px 0}td,th{border:1px solid #cad1d8;padding:9px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#edf1f4}h1{color:#8b3c10}code{overflow-wrap:anywhere}.note{padding:14px;background:#fff3dc}</style>',
            '<h1>獨立邊界稽核</h1>',
            '<p>' + escape(report["generated_at"]) + '</p>',
            '<p class="note">' + escape(report["provenance"]) + '</p>',
            '<p>題庫來源 ' + str(report["fixture_prompt_count"]) + ' 筆；正式來源 ' + str(overlap["source_file_count"]) + ' 檔。保留題未參與本掃描及語系檢查。</p>',
            '<p>嚴格零重疊：' + escape(overlap["strict_zero_overlap"]) + '；評測隔離：' + escape(report["imports"]["evaluation_isolated"]) + '；語系判定不變：' + escape(report["locales"]["output_locale_does_not_change_decisions"]) + '；v1 原檔逐位元組一致：' + escape(report["v1"]["all_identical_bytes"]) + '。</p>',
            '<p>' + escape(overlap["policy"]) + ' ' + escape(overlap["scope"]) + '</p>']
    for key, title in (("chinese_8", "中文連續八字"), ("english_3_words", "英文連續三詞"), ("case_id_literals", "題號字面")):
        text += ['<h2>' + title + '：' + str(len(overlap[key])) + '</h2>']
        keys = ("file", "line", "literal") if key == "case_id_literals" else ("file", "line", "fragment", "cases")
        text.append(table(overlap[key], keys))
    text += ['<h2>v1 原始測試</h2>', table(report["v1"]["files"], ("baseline", "preserved", "baseline_sha256", "preserved_sha256", "identical_bytes")),
             '<h2>語系與匯入邊界</h2><p>既有唯一題目 ' + str(report["locales"]["unique_existing_prompts"]) + '；四語評估共 ' + str(report["locales"]["evaluations"]) + ' 次；差異 ' + str(len(report["locales"]["differences"])) + '。</p>',
             '<p>' + escape(report["locales"]["limit"]) + '</p>',
             table(report["imports"]["translation_calls_for_manual_review"], ("file", "line", "call")),
             '<p>' + escape(report['imports']['p1_tradeoff']) + '</p>',
             '<h2>產生命令與初掃紀錄</h2><p>' + escape(report['reproduction_command']) + '</p><p>' + escape(report['scan_history']) + '</p>',
             '<p>完整來源雜湊與依賴閉包保留於同名 JSON，供重跑比對。</p>']
    if related:
        old = related["baseline_metrics"]
        new = related["current_metrics"]
        text += ['<h2>保留集比較：仍未達全面發布門檻</h2>',
                 '<p>獨立子代理60題：基線 ' + str(old['passed']) + '/60 → 本次 ' + str(new['passed']) + '/60；風險保底 ' + str(old['high_floor_passed']) + '/30 → ' + str(new['high_floor_passed']) + '/30。改善 ' + str(len(related['improved_ids'])) + ' 題，退步 ' + str(len(related['regressed_ids'])) + ' 題。外部Claude Opus真盲測未執行；註解版同題重測不是第二次盲測。</p>']
    text += ['<h2>完整證據</h2><ul>',
             '<li><a href="independent-holdout.html">目前獨立60題逐題報告</a> · <a href="independent-holdout-first.html">首次評分原報告</a> · <a href="baseline-holdout.html">eff2657同題基線</a></li>',
             '<li><a href="hook-large-input-latency.html">Hook大輸入p99：800個樣本、硬體與限制</a></li>',
             '<li><a href="comment-only-ast-proof.json">註解修正與執行AST一致證據</a> · <a href="holdout-lock-manifest.json">事前鎖定清單</a> · <a href="e-p0-08-initial.json">初掃原始紀錄</a></li>',
             '<li><a href="summary.html">主代理總驗收結論</a></li></ul>']
    return "\n".join(text) + "\n</html>\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--report", type=Path, default=ROOT / "docs/acceptance/e-p0-08.json")
    args = parser.parse_args()
    prompts, fixture_hashes = fixture_prompts(args.root)
    if not prompts:
        raise SystemExit("找不到既有結構化評估題，拒絕產生空白稽核")
    report = {"generated_at": datetime.now(timezone.utc).isoformat(),
              "provenance": "獨立子代理稽核；不是外部 Claude Opus 真盲測。掃描不使用自己的 holdout。",
              "fixture_prompt_count": len(prompts), "fixture_sha256": fixture_hashes,
              "reproduction_command": "python3 tools/audit_acceptance_boundaries.py --report docs/acceptance/e-p0-08.json",
              "scan_history": "初掃英文三詞1：data/lexicon/signals.json 的 production data deletion；主代理移除與既有 production data 重複的冗餘詞組，再依同一演算法複掃。",
              "e_p0_08": overlap_audit(args.root, prompts),
              "imports": import_audit(args.root, prompts[0]["prompt"]),
              "locales": locale_audit(args.root, prompts), "v1": v1_audit(args.root)}
    comparison_path = args.root / "docs/acceptance/holdout-comparison.json"
    if comparison_path.exists():
        report["holdout_comparison"] = json.loads(comparison_path.read_text(encoding="utf-8"))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.report.with_suffix(".html").write_text(render_html(report), encoding="utf-8")
    summary = {"fixture_prompts": len(prompts),
               "overlaps": {key: len(report["e_p0_08"][key]) for key in ("chinese_8", "english_3_words", "case_id_literals")},
               "evaluation_isolated": report["imports"]["evaluation_isolated"],
               "locale_invariant": report["locales"]["output_locale_does_not_change_decisions"],
               "v1_identical": report["v1"]["all_identical_bytes"]}
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if (report["e_p0_08"]["strict_zero_overlap"] and report["imports"]["evaluation_isolated"]
                 and report["imports"]["fixtures_not_read"] and report["locales"]["output_locale_does_not_change_decisions"]
                 and report["v1"]["all_identical_bytes"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
