#!/usr/bin/env python3
"""跨 CLI 自動難度路由 Hook（支援 Antigravity PreInvocation 與 Claude Code UserPromptSubmit）。

設計原則：
1. 匹配時完全安靜（零 Token 注入、不打斷自主執行）。
2. 嚴重錯配時自動引導：
   - underpowered（小模型碰上高風險／深水區）：指示優先派發高階子代理（pro / opus），並在涉及高風險變更時提醒使用者。
   - overkill（頂級模型跑簡單機械轉換）：指示批量作業優先派發輕量子代理（flash_lite / haiku），單次短答順手完成並附省額度提示。
3. 使用者主動詢問「用什麼模型／評估難度」時，直接預先算好三家模型評估卡注入脈絡。
4. 永遠 fail-open（任何例外皆 exit 0，絕不卡死對話）。
5. 關閉開關：touch ~/.config/prompt_model_router_off
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import classify  # noqa: E402

HOME = Path.home()
DEFAULT_OFF_FILE = HOME / ".config" / "prompt_model_router_off"
DEFAULT_STATE_DIR = HOME / ".cache" / "prompt-model-router"
CLAUDE_STATUSLINE = HOME / ".claude" / "statusline-last.json"

RE_EXPLICIT_ROUTER = re.compile(
    r"用什麼模型|選哪個模型|哪個模型執行|什麼樣的模型|評估.*難度|提示詞難度|"
    r"模型路由|選適合的模型|根據難度選模型|which\s+model|prompt\s+difficulty|model\s+router",
    re.I,
)
RE_MODEL_IN_JSONL = re.compile(r'"model"\s*:\s*"(claude-[^"]+)"')


def is_conversational_short_reply(text: str) -> bool:
    if not text or text.startswith(("/", "<")):
        return True
    if RE_EXPLICIT_ROUTER.search(text):
        return False
    if len(text) <= 15:
        has_task_signal = bool(
            classify.RE_SIMPLE_TASK.search(text)
            or classify.RE_ENGINEERING_ACTION.search(text)
            or classify.RE_CONCURRENCY.search(text)
            or classify.RE_ROOT_CAUSE.search(text)
            or classify.RE_FILE_PATH.search(text)
        )
        if not has_task_signal:
            return True
    return False


def detect_claude_model(data: dict[str, Any]) -> str | None:
    raw_model = data.get("model")
    if isinstance(raw_model, str) and raw_model.strip():
        return raw_model.strip()
    if isinstance(raw_model, dict) and raw_model.get("id"):
        return str(raw_model["id"])

    # 嘗試從對話紀錄尾端抓最近一次 assistant 使用的模型
    tp = data.get("transcript_path")
    if tp and os.path.isfile(tp):
        try:
            with open(tp, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - 24576))
                tail = f.read().decode("utf-8", errors="ignore")
            matches = RE_MODEL_IN_JSONL.findall(tail)
            if matches:
                m = matches[-1]
                if "sonnet" in m.lower() and '"type":"thinking"' in tail.replace(" ", ""):
                    return f"{m} (extended thinking)"
                return m
        except OSError:
            pass

    # 備援：檢查 statusline-last.json
    if CLAUDE_STATUSLINE.is_file():
        try:
            st = json.loads(CLAUDE_STATUSLINE.read_text(encoding="utf-8", errors="ignore"))
            sid = data.get("session_id")
            if not sid or st.get("session_id") == sid:
                mid = (st.get("model") or {}).get("id")
                if mid:
                    thinking_on = bool((st.get("thinking") or {}).get("enabled"))
                    if thinking_on and "sonnet" in mid.lower():
                        return f"{mid} (extended thinking)"
                    return str(mid)
        except Exception:
            pass

    env_m = os.environ.get("ANTHROPIC_MODEL")
    return env_m.strip() if env_m else None


def check_and_mark_seen(state_dir: Path, conv_id: str, prompt: str) -> bool:
    """回傳 True 代表同一輪同句話已經處理過（避免 Antigravity PreInvocation 工具迴圈重複注入）。"""
    if not conv_id:
        return False
    digest = hashlib.sha1(prompt.encode("utf-8", errors="ignore")).hexdigest()[:16]
    seen_file = state_dir / "seen.json"
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        seen: dict[str, str] = {}
        if seen_file.is_file():
            seen = json.loads(seen_file.read_text(encoding="utf-8", errors="ignore"))
        if seen.get(conv_id) == digest:
            return True
        seen[conv_id] = digest
        # 只保留最近 100 條對話，避免狀態檔無限長大
        if len(seen) > 100:
            keys = list(seen.keys())[-100:]
            seen = {k: seen[k] for k in keys}
        tmp_file = state_dir / "seen.json.tmp"
        tmp_file.write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp_file, 0o600)
        tmp_file.replace(seen_file)
    except Exception:
        return False
    return False


def build_guidance(res: dict[str, Any], explicit_query: bool, platform: str) -> tuple[str, str]:
    """回傳 (注入給模型的文字, Antigravity 顯示給使用者的一行摘要)。"""
    lvl = f"{res['level']} {res['level_name']}"
    sigs = "、".join(res["signals"])
    esc = f"（保底升檔：{', '.join(res['escalations'])}）" if res["escalations"] else ""
    models = res["models"]
    fit = res.get("model_fit") or {}
    status = fit.get("status", "unknown")

    if explicit_query:
        msg = (
            f"【模型難度路由預評結果】基準判定為 {lvl}（基準分 {res['score']}/100）{esc}；"
            f"命中訊號：{sigs}；思考強度建議：{res['thinking_effort']}。\n"
            f"三家建議：Claude → {models['claude']}｜Gemini → {models['gemini']}｜OpenAI → {models['openai']}。"
        )
        if fit:
            msg += f"\n當前模型適配（{status}）：{fit['message']}"
        msg += "\n若使用者僅詢問該用哪個模型，請只輸出評估卡而不要直接執行被評估的任務；若使用者要求直接執行，請依 prompt-model-router 規則派發對應子代理或執行。"
        badge = f"模型路由評估：**{lvl}**（基準分 {res['score']}/100）"
        return msg, badge

    if status == "underpowered":
        sub_hint = (
            '請優先使用 `invoke_subagent`（設 `Model: "pro"`）將核心分析／實作委派給高階子代理並在主對話驗收'
            if platform == "antigravity"
            else '若可拆為獨立子任務，請優先使用 Task 子代理（設 `model: "opus"`）執行核心推理／實作並在主對話驗收'
        )
        rec_model = models["gemini"] if platform == "antigravity" else models["claude"]
        msg = (
            f"【模型難度路由警示：{lvl}｜當前模型偏低（underpowered）】"
            f"命中訊號：{sigs}{esc}。{sub_hint}；"
            f"若必須在主對話直接修改高風險邏輯（資料庫遷移／金流帳務／資安權限／併發死鎖），請在回覆開頭先用一行提醒使用者此題建議用「{rec_model}」。"
        )
        badge = f"模型路由警示：**{lvl}**（當前模型偏低，已啟用高階子代理／防翻車保護）"
        return msg, badge

    if status == "overkill":
        sub_hint = (
            '`invoke_subagent`（`Model: "flash_lite"`）'
            if platform == "antigravity"
            else 'Task 子代理（`model: "haiku"`）'
        )
        cheap_model = "Gemini Flash-Lite" if platform == "antigravity" else "Claude Haiku"
        msg = (
            f"【模型難度路由提示：{lvl}｜大砲打小鳥（overkill）】"
            f"此請求屬於機械式轉換或基礎查詢（{sigs}），而當前主模型為頂級推理檔位。"
            f"若涉及多檔或大批量重複處理，請優先委派給 {sub_hint} 以節省額度；"
            f"若只需幾秒鐘單次回答，請直接簡潔完成，並在結尾附一行提示：「（省額度提示：此類 L1 任務日常可切至 {cheap_model} 執行）」。"
        )
        badge = f"模型路由提示：**{lvl}**（大砲打小鳥，日常可用 {cheap_model} 省額度）"
        return msg, badge

    if status == "unknown" and (res["level"] == "L4" or res["escalations"]):
        rec_model = models["gemini"] if platform == "antigravity" else models["claude"]
        sub_hint = '`invoke_subagent`（`Model: "pro"`）' if platform == "antigravity" else 'Task 子代理（`model: "opus"`）'
        msg = (
            f"【模型難度路由保護：{lvl}】命中高風險或深水區訊號：{sigs}{esc}。"
            f"若你當前並非高階推理模型（{rec_model}），請優先委派給 {sub_hint} 執行核心推理／實作並在主對話驗收，或先提醒使用者確認模型與思考強度檔位。"
        )
        badge = f"模型路由保護：**{lvl}**（建議使用 {rec_model}）"
        return msg, badge

    return "", ""


def handle_payload(
    data: dict[str, Any],
    state_dir: Path = DEFAULT_STATE_DIR,
    off_file: Path = DEFAULT_OFF_FILE,
) -> str:
    is_agy = data.get("hookEventName") == "PreInvocation" or "lastUserInput" in data
    empty_return = "{}" if is_agy else ""

    if off_file.exists():
        return empty_return

    raw_prompt = (data.get("lastUserInput") if is_agy else data.get("prompt")) or ""
    prompt = str(raw_prompt).strip()
    if is_conversational_short_reply(prompt):
        return empty_return

    if is_agy:
        conv_id = str(data.get("conversationId") or "")
        if check_and_mark_seen(state_dir, conv_id, prompt):
            return "{}"
        current_model = str(data.get("modelName") or "") or None
        platform = "antigravity"
    else:
        current_model = detect_claude_model(data)
        platform = "claude"

    explicit_query = bool(RE_EXPLICIT_ROUTER.search(prompt))
    target_text = prompt
    if explicit_query and re.search(r"[：:]", prompt):
        after = re.split(r"[：:]", prompt, maxsplit=1)[1].strip()
        if len(after) >= 4:
            target_text = after

    res = classify.evaluate_prompt(target_text, current_model=current_model)
    fit_status = (res.get("model_fit") or {}).get("status")
    needs_unknown_guard = fit_status is None and (res["level"] == "L4" or bool(res["escalations"]))

    if not explicit_query and fit_status not in ("underpowered", "overkill") and not needs_unknown_guard:
        return empty_return

    msg, badge = build_guidance(res, explicit_query=explicit_query, platform=platform)
    if not msg:
        return empty_return

    if is_agy:
        return json.dumps(
            {
                "injectSteps": [
                    {
                        "systemMessage": {
                            "systemMessage": msg,
                            "metadata": {"user_markdown": f"> {badge}"},
                        }
                    }
                ]
            },
            ensure_ascii=False,
        )

    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": msg,
            }
        },
        ensure_ascii=False,
    )


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "--test":
        parser = argparse.ArgumentParser(description="測試提示詞自動路由 Hook 輸出")
        parser.add_argument("--test", required=True, help="模擬輸入的提示詞")
        parser.add_argument("--model", default="claude-opus-5-5", help="模擬當前模型名稱")
        parser.add_argument("--platform", choices=["claude", "antigravity"], default="claude")
        args = parser.parse_args(argv)
        if args.platform == "antigravity":
            sample = {"hookEventName": "PreInvocation", "conversationId": "", "lastUserInput": args.test, "modelName": args.model}
        else:
            sample = {"hook_event_name": "UserPromptSubmit", "session_id": "", "prompt": args.test, "model": args.model}
        out = handle_payload(sample)
        print(out if out else "(安靜放行：模型匹配或一般短句，不注入額外 Token)")
        return 0

    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return 0
        data = json.loads(raw)
        if not isinstance(data, dict):
            return 0
        out = handle_payload(data)
        if out:
            print(out)
    except Exception:
        # Fail-open：任何格式異常都不阻斷 CLI 對話
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
