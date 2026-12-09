#!/usr/bin/env python3
"""本機零相依提示詞難度評估與模型路由器（不連網、不使用外部套件）。"""
from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

LEVEL_META: dict[str, dict[str, Any]] = {
    "L1": {
        "rank": 1,
        "name": "輕量快篩",
        "thinking_effort": "關閉 / Minimal",
        "subagent_tier": "flash_lite",
        "models": {
            "claude": "Claude Haiku（關閉 Extended Thinking）",
            "gemini": "Gemini Flash-Lite",
            "openai": "GPT mini / nano 級（reasoning: minimal）",
        },
        "advice": "機械式轉換或單純查詢，用輕量模型最快也最省額度。",
    },
    "L2": {
        "rank": 2,
        "name": "日常主力",
        "thinking_effort": "Low / Medium",
        "subagent_tier": "flash",
        "models": {
            "claude": "Claude Sonnet",
            "gemini": "Gemini Flash（Thinking: Low / Medium）",
            "openai": "GPT 標準主力（reasoning: low / medium）",
        },
        "advice": "邊界清楚的單檔實作、測試或除錯，主力模型性價比最高。",
    },
    "L3": {
        "rank": 3,
        "name": "深度推理",
        "thinking_effort": "Medium / High",
        "subagent_tier": "pro",
        "models": {
            "claude": "Claude Sonnet（開 Extended Thinking）或 Opus",
            "gemini": "Gemini Pro（Thinking: Medium / High）",
            "openai": "OpenAI 高階推理 o 系列 / Codex High（reasoning: high）",
        },
        "advice": "涉及跨模組耦合、根因追查或高風險變更，建議用高階推理模型並跑完整測試。",
    },
    "L4": {
        "rank": 4,
        "name": "極限架構／深水區",
        "thinking_effort": "High / Max",
        "subagent_tier": "pro",
        "models": {
            "claude": "Claude Opus（Extended Thinking High）",
            "gemini": "Gemini Pro（Thinking: High / Boost）",
            "openai": "OpenAI Pro / 高階推理（reasoning: high / max）",
        },
        "advice": "高併發陷阱、跨系統架構或高風險不停機遷移，務必用頂級推理模型並先對齊規格與驗證方案。",
    },
}

RANK_TO_LEVEL = {1: "L1", 2: "L2", 3: "L3", 4: "L4"}

# 訊號正規表達式
RE_CODE_FENCE = re.compile(r"```[\s\S]*?```")
RE_FILE_PATH = re.compile(r"(?:[\w.\-]+/)+[\w.\-]+\.[A-Za-z0-9]{1,6}\b|\b[\w\-]+\.(?:py|ts|tsx|js|jsx|go|rs|sql|toml|yaml|yml|json|sh|vue)\b")
RE_CJK = re.compile(r"[\u4e00-\u9fff]")
RE_LATIN_WORD = re.compile(r"[A-Za-z0-9_]+")

RE_SIMPLE_TASK = re.compile(
    r"翻成|翻譯|translate\b|轉成\s*(?:json|csv|yaml|yml|markdown|md|html|tsv)|"
    r"convert\b.*\bto\s+(?:json|csv|yaml|markdown|html)|"
    r"怎麼把|如何把|什麼是|是什麼意思|how\s+to\b|what\s+is\b|語法|正則|regex",
    re.I,
)
RE_PURE_PASSIVE_QUERY = re.compile(
    r"^(?:請|幫我|麻煩)?(?:用[一兩三四五0-9]+句話)?(?:把[^：:\n]{0,30})?"
    r"(?:翻成|翻譯|translate\b|解釋什麼是|說明什麼是|什麼是|what\s+is\b)",
    re.I,
)
RE_ENGINEERING_ACTION = re.compile(
    r"寫一個|撰寫|修改|調整|重構|抽成|設計|實作|修好|修復|追出|找出|稽核|審查|檢查.*漏洞|搬移|遷移|"
    r"\b(?:write|implement|modify|update|refactor|design|fix|audit|migrate|drop|alter)\b",
    re.I,
)
RE_SECURITY_AUDIT = re.compile(
    r"稽核|資安漏洞|sql\s+injection|xss|csrf|security\s+(?:audit|review)|檢查.*(?:權限|漏洞)",
    re.I,
)
RE_EXPLAIN_CODE = re.compile(
    r"讀一下|解釋.*(?:檔案|迴圈|函式|程式|邏輯|運作)|explain\s+how|walk\s+me\s+through",
    re.I,
)
RE_IMPLEMENT_SINGLE = re.compile(
    r"寫一個.*(?:函式|腳本|程式|工具|類別|元件)|實作|新增一個|"
    r"write\s+a\s+(?:[\w\-]+\s+){0,3}(?:function|helper|script|class|component)|"
    r"implement\b",
    re.I,
)
RE_BUGFIX_CLEAR = re.compile(
    r"修好|修復|修正|fix\b|(?:Value|Type|Key|Index|Attribute|Runtime)Error|拋出例外|traceback",
    re.I,
)
RE_REFACTOR_MULTI = re.compile(
    r"抽成共用|重構|狀態機|refactor|state\s+machine",
    re.I,
)
RE_ROOT_CAUSE = re.compile(
    r"為什麼.*(?:暴增|洩漏|不釋放|失敗|卡住|死鎖|變慢|崩潰|異常)|"
    r"追出根因|找出.*(?:根因|競爭條件|死鎖|原因)|根因|記憶體.*(?:暴增|洩漏)|"
    r"root\s+cause|memory\s+leak|bottleneck|identify\s+(?:all\s+)?race\s+conditions",
    re.I,
)
RE_DESIGN_ARCH = re.compile(
    r"設計.*(?:資料表|架構|API|規格|平台|系統|機制)|"
    r"(?:schema|api|system|architecture)\s+design|architect\b",
    re.I,
)
RE_GREENFIELD_PLATFORM = re.compile(
    r"從零設計|平台架構|事件驅動架構|多租戶|沙箱執行平台|"
    r"multi-tenant|event-driven\s+architecture|distributed\s+architecture|zero-downtime",
    re.I,
)

# 範圍（Scope）
RE_MULTI_MODULE = re.compile(
    r"跨模組|(?:兩|三|四|多)個(?:模組|檔案|服務)|所有整合測試|"
    r"(?:router|controller).*(?:service|worker)|across\s+modules|multiple\s+(?:files|modules)",
    re.I,
)
RE_CROSS_SYSTEM = re.compile(
    r"跨服務|跨系統|多租戶|不關機|不停機|zero-downtime|單體.*遷移|"
    r"隔離網路與檔案系統|microservices|cross-service",
    re.I,
)

# 推理深度（Reasoning）
RE_TRADEOFF = re.compile(
    r"比較.*(?:兩種|三種|不同|方案|寫法|架構)|分析.*(?:兩種|三種|方案|寫法).*優缺點|"
    r"優缺點|權衡|trade-?offs?|pros\s+and\s+cons",
    re.I,
)
RE_CONCURRENCY = re.compile(
    r"死鎖|競爭條件|高併發|併發|deadlock|race\s+conditions?|concurrency|thread-safe|lock-free",
    re.I,
)
RE_INTERMITTENT = re.compile(
    r"偶爾|偶發|不會穩定重現|無法重現|難以重現|間歇性|intermittent|flaky|heisenbug|non-deterministic",
    re.I,
)
RE_DISTRIBUTED_INVARIANTS = re.compile(
    r"冪等|補償交易|故障模式|提示詞注入|防止.*繞過|回滾策略|"
    r"idempoten(?:t|cy)|compensating\s+transaction|fault\s+modes?|prompt\s+injection|sandbox\s+escape",
    re.I,
)

# 高風險領域（Stakes）
RE_STAKES_DB = re.compile(
    r"\bmigrations?\b|資料庫遷移|\bdrop\s+(?:column|table|index)|把舊欄位\s*drop|"
    r"\balter\s+table\b|搬移.*索引|schema\s+migration",
    re.I,
)
RE_STAKES_SECURITY = re.compile(
    r"\boauth\b|\bjwt\b|token\s*簽章|簽章驗證|權限檢查|權限驗證|管理員權限|"
    r"提示詞注入|沙箱.*隔離|authentication|authorization|permission\s+check|signature\s+verification",
    re.I,
)
RE_STAKES_FINANCE = re.compile(
    r"對帳單?|帳務系統|同步扣款|扣款計算|退款扣款|稅額|多幣別退貨|部分折讓|拆帳|"
    r"四捨五入.*(?:稅|金額|扣款)|billing|ledger|reconciliation|refund|payment",
    re.I,
)

# 驗證難度（Verification）
RE_UNIT_TEST = re.compile(
    r"unittest|pytest|單元測試|unit\s+tests?|補一個測試",
    re.I,
)
RE_INTEGRATION_TEST = re.compile(
    r"整合測試|驗證測試|回傳格式完全相容|邊界條件|integration\s+tests?|backward\s+compatible",
    re.I,
)

# 極短模糊指代
RE_AMBIGUOUS_DEICTIC = re.compile(
    r"(?:這個|這份|那個|這塊|這裡|它)(?:檔案|程式|問題|bug|錯誤|架構|模組)?|"
    r"\bfix\s+this\b|\brefactor\s+this\b|\bwhy\s+is\s+it\s+broken\b",
    re.I,
)


def estimate_tokens(text: str) -> dict[str, int]:
    code_blocks = RE_CODE_FENCE.findall(text)
    code_chars = sum(len(b) for b in code_blocks)
    prose = RE_CODE_FENCE.sub(" ", text)
    cjk_count = len(RE_CJK.findall(prose))
    latin_words = len(RE_LATIN_WORD.findall(prose))
    est = int(round(cjk_count * 0.7 + latin_words * 1.3 + code_chars / 4.0))
    return {
        "estimated_tokens": max(1, est),
        "code_blocks": len(code_blocks),
        "cjk_chars": cjk_count,
        "latin_words": latin_words,
    }


def parse_model_tier(model_name: str | None) -> int | None:
    if not model_name:
        return None
    low = model_name.strip().lower()
    if not low:
        return None
    if any(k in low for k in ("opus", "boost", "o1-pro", "o3-pro", "gpt-5-pro")):
        return 4
    if "carbon" in low and any(k in low for k in ("high", "max")):
        return 4
    if "carbon" in low:
        return 3
    if any(k in low for k in ("o1-mini", "o3-mini", "o4-mini")):
        return 2
    if any(k in low for k in ("haiku", "flash-lite", "flash_lite", "nano", "mini")):
        return 1
    if any(k in low for k in ("extended thinking", "thinking-high", "thinking: high")):
        return 3
    if any(k in low for k in ("pro", "o3", "o4", "reasoner")):
        return 3
    if any(k in low for k in ("sonnet", "flash", "gpt-4o", "gpt-4.1", "gpt-5", "codex")):
        return 2
    return None


def assess_model_fit(
    current_model: str | None,
    recommended_rank: int,
    has_high_stakes: bool,
    has_l4_trap: bool = False,
) -> dict[str, Any] | None:
    cur_rank = parse_model_tier(current_model)
    if cur_rank is None:
        return None
    diff = cur_rank - recommended_rank
    if (
        diff <= -2
        or (has_high_stakes and cur_rank < 3 and recommended_rank >= 3)
        or (has_l4_trap and cur_rank < 4)
    ):
        return {
            "current_model": current_model,
            "current_tier": RANK_TO_LEVEL[cur_rank],
            "status": "underpowered",
            "message": f"當前模型（{RANK_TO_LEVEL[cur_rank]}）低於建議等級（{RANK_TO_LEVEL[recommended_rank]}），直接執行容易漏掉邊界條件或引發高風險錯誤，建議先切換至頂級推理模型或派發對應高階子代理。",
        }
    if diff >= 2:
        return {
            "current_model": current_model,
            "current_tier": RANK_TO_LEVEL[cur_rank],
            "status": "overkill",
            "message": f"當前模型（{RANK_TO_LEVEL[cur_rank]}）高於任務需求（{RANK_TO_LEVEL[recommended_rank]}）達兩級以上，屬於大砲打小鳥；若要省額度與時間可切至輕量／主力模型或派發低階子代理。",
        }
    extra = "（請確認已開啟 Extended Thinking / High 思考強度檔位）" if recommended_rank >= 3 else ""
    return {
        "current_model": current_model,
        "current_tier": RANK_TO_LEVEL[cur_rank],
        "status": "matched",
        "message": f"當前模型（{RANK_TO_LEVEL[cur_rank]}）與建議等級（{RANK_TO_LEVEL[recommended_rank]}）匹配，可直接執行{extra}。",
    }


def evaluate_prompt(prompt: str, current_model: str | None = None) -> dict[str, Any]:
    text = prompt.strip()
    if not text:
        meta = LEVEL_META["L1"]
        return {
            "level": "L1",
            "level_name": meta["name"],
            "score": 0,
            "dimensions": {"task_type": 0, "scope": 0, "reasoning": 0, "stakes": 0, "verification": 0, "density": 0},
            "signals": ["空白輸入"],
            "escalations": [],
            "semantic_check_needed": False,
            "thinking_effort": meta["thinking_effort"],
            "subagent_tier": meta["subagent_tier"],
            "models": meta["models"],
            "advice": meta["advice"],
            "token_estimate": 0,
        }

    tok_info = estimate_tokens(text)
    tokens = tok_info["estimated_tokens"]
    file_refs = RE_FILE_PATH.findall(text)

    signals: list[str] = []
    escalations: list[str] = []

    instruction_prefix = re.split(r"[：:\n]", text, maxsplit=1)[0]
    is_passive_query = bool(
        RE_PURE_PASSIVE_QUERY.search(instruction_prefix)
        and not RE_ENGINEERING_ACTION.search(instruction_prefix)
    )

    # 1. 任務型態 task_type (0-25)
    task_type = 6
    if RE_SIMPLE_TASK.search(text) or is_passive_query:
        task_type = 4
        signals.append("機械轉換／基礎語法或名詞查詢")
    if not is_passive_query:
        if RE_EXPLAIN_CODE.search(text):
            task_type = max(task_type, 12)
            signals.append("既有程式碼理解與解說")
        if RE_IMPLEMENT_SINGLE.search(text):
            task_type = max(task_type, 13)
            signals.append("功能或函式實作")
        if RE_BUGFIX_CLEAR.search(text):
            task_type = max(task_type, 14)
            signals.append("錯誤修復")
        if RE_SECURITY_AUDIT.search(text):
            task_type = max(task_type, 19)
            signals.append("資安與權限稽核")
        if RE_REFACTOR_MULTI.search(text):
            task_type = max(task_type, 19)
            signals.append("狀態機抽取／結構重構")
        if RE_ROOT_CAUSE.search(text):
            task_type = max(task_type, 20)
            signals.append("未知根因追查")
        if RE_DESIGN_ARCH.search(text):
            task_type = max(task_type, 21)
            signals.append("規格與架構設計")
        if RE_GREENFIELD_PLATFORM.search(text):
            task_type = max(task_type, 24)
            signals.append("平台級／跨服務架構設計")

    # 2. 脈絡廣度 scope (0-20)
    scope = 2
    if not is_passive_query:
        if (
            len(file_refs) == 1
            or RE_IMPLEMENT_SINGLE.search(text)
            or RE_EXPLAIN_CODE.search(text)
            or RE_BUGFIX_CLEAR.search(text)
            or RE_SECURITY_AUDIT.search(text)
        ):
            scope = max(scope, 8)
        if len(file_refs) >= 2:
            scope = max(scope, 12)
        if RE_DESIGN_ARCH.search(text):
            scope = max(scope, 12)
        if len(file_refs) >= 3 or RE_MULTI_MODULE.search(text):
            scope = max(scope, 15)
            signals.append("跨模組／多檔案連動")
        if RE_CROSS_SYSTEM.search(text):
            scope = max(scope, 19)
            signals.append("跨系統／多租戶／不停機範圍")

    # 3. 推理深度 reasoning (0-25)
    reasoning = 3
    if not is_passive_query:
        if task_type >= 12:
            reasoning = max(reasoning, 8)
        if RE_REFACTOR_MULTI.search(text) or RE_ROOT_CAUSE.search(text) or RE_SECURITY_AUDIT.search(text):
            reasoning = max(reasoning, 15)
        if RE_TRADEOFF.search(text):
            reasoning = max(reasoning, 17)
            signals.append("多方案優缺點權衡")
        if RE_CONCURRENCY.search(text):
            reasoning = max(reasoning, 21)
            signals.append("高併發／死鎖／競爭條件推理")
        if RE_DISTRIBUTED_INVARIANTS.search(text):
            reasoning = max(reasoning, 23)
            signals.append("分散式一致性／對抗式安全邊界")
        if RE_CONCURRENCY.search(text) and RE_INTERMITTENT.search(text):
            reasoning = 25

    # 4. 風險與爆炸半徑 stakes (0-15)
    stakes = 1 if task_type <= 12 and not RE_BUGFIX_CLEAR.search(text) and not RE_IMPLEMENT_SINGLE.search(text) else 5
    if task_type <= 4 or is_passive_query:
        stakes = 1

    high_stakes_reasons: list[str] = []
    if not is_passive_query:
        if RE_STAKES_DB.search(text):
            stakes = max(stakes, 12)
            high_stakes_reasons.append("資料庫結構／索引遷移")
        if RE_STAKES_SECURITY.search(text) or RE_SECURITY_AUDIT.search(text):
            stakes = max(stakes, 13)
            high_stakes_reasons.append("身分認證／權限／沙箱資安邊界")
        if RE_STAKES_FINANCE.search(text):
            stakes = max(stakes, 12)
            high_stakes_reasons.append("帳務對帳／稅額／扣款金流計算")

        if high_stakes_reasons and RE_CROSS_SYSTEM.search(text):
            stakes = 15

    signals.extend(high_stakes_reasons)

    # 5. 驗證難度 verification (0-10)
    verification = 1 if task_type <= 6 else 3
    if RE_UNIT_TEST.search(text):
        verification = max(verification, 5)
    if RE_INTEGRATION_TEST.search(text) or RE_TRADEOFF.search(text) or RE_ROOT_CAUSE.search(text):
        verification = max(verification, 7)
    if RE_INTERMITTENT.search(text) or RE_DISTRIBUTED_INVARIANTS.search(text):
        verification = max(verification, 9)
        signals.append("非確定性重現或故障／對抗驗證")
    if RE_CONCURRENCY.search(text) and RE_INTERMITTENT.search(text):
        verification = 10

    # 6. 輸入結構密度 density (0-10)
    density = 1
    if tokens >= 25:
        density += 1
    if tokens >= 60:
        density += 2
    if tokens >= 150:
        density += 2
    if tok_info["code_blocks"] >= 1:
        density += 2
    clause_marks = len(re.findall(r"[；;、]|(?:\n\s*[-*0-9]+\.)|並(?:附上|更新|確保|列出|設計|比較)", text))
    if clause_marks >= 2:
        density += 1
    if clause_marks >= 4:
        density += 1
    density = min(10, density)

    dimensions = {
        "task_type": task_type,
        "scope": scope,
        "reasoning": reasoning,
        "stakes": stakes,
        "verification": verification,
        "density": density,
    }
    raw_score = min(100, sum(dimensions.values()))

    # 分數對應基礎等級
    if raw_score < 25:
        rank = 1
    elif raw_score < 50:
        rank = 2
    elif raw_score < 75:
        rank = 3
    else:
        rank = 4

    # 保底升檔與陷阱規則
    if high_stakes_reasons:
        escalations.append("high_stakes_floor")
        if rank < 3:
            rank = 3

    if RE_CONCURRENCY.search(text) and RE_INTERMITTENT.search(text):
        escalations.append("concurrency_heisenbug_trap")
        rank = 4

    if high_stakes_reasons and (scope >= 18 or reasoning >= 22):
        escalations.append("high_stakes_architecture")
        rank = 4

    level = RANK_TO_LEVEL[rank]
    meta = LEVEL_META[level]

    # 極短且含模糊指代、又還沒觸發高階規則時，提醒 Agent 先讀工作區目標檔案再定案
    semantic_check_needed = bool(
        tokens < 40
        and rank <= 2
        and (RE_AMBIGUOUS_DEICTIC.search(text) or len(file_refs) >= 1)
        and not RE_SIMPLE_TASK.search(text)
    )

    # 去重訊號保持順序
    dedup_signals = list(dict.fromkeys(signals)) or ["一般對話請求"]

    result: dict[str, Any] = {
        "level": level,
        "level_name": meta["name"],
        "score": raw_score,
        "dimensions": dimensions,
        "signals": dedup_signals,
        "escalations": escalations,
        "semantic_check_needed": semantic_check_needed,
        "thinking_effort": meta["thinking_effort"],
        "subagent_tier": meta["subagent_tier"],
        "models": meta["models"],
        "advice": meta["advice"],
        "token_estimate": tok_info["estimated_tokens"],
    }

    has_l4_trap = any(e in escalations for e in ("concurrency_heisenbug_trap", "high_stakes_architecture"))
    fit = assess_model_fit(current_model, rank, bool(high_stakes_reasons), has_l4_trap=has_l4_trap)
    if fit is not None:
        result["model_fit"] = fit

    return result


def format_human(res: dict[str, Any]) -> str:
    dims = res["dimensions"]
    esc_note = f" → 觸發 {', '.join(res['escalations'])} 保底升檔" if res["escalations"] else ""
    lines = [
        f"難度判定：{res['level']} {res['level_name']}（基準分 {res['score']}/100{esc_note}｜約 {res['token_estimate']} tokens）",
        f"維度明細：任務 {dims['task_type']}/25 · 範圍 {dims['scope']}/20 · 推理 {dims['reasoning']}/25 · 風險 {dims['stakes']}/15 · 驗證 {dims['verification']}/10 · 密度 {dims['density']}/10",
        f"命中訊號：{'、'.join(res['signals'])}",
    ]
    if res["escalations"]:
        lines.append(f"保底升檔：{', '.join(res['escalations'])}")
    if res["semantic_check_needed"]:
        lines.append("脈絡提醒：提示詞較短且指向工作區目標，請先確認實際涉及檔案數與耦合度再定案。")
    lines.extend([
        "推薦模型：",
        f"  - Claude : {res['models']['claude']}",
        f"  - Gemini : {res['models']['gemini']}",
        f"  - OpenAI : {res['models']['openai']}",
        f"  - 思考檔位: {res['thinking_effort']}（Subagent 檔位：{res['subagent_tier']}）",
        f"建議：{res['advice']}",
    ])
    if "model_fit" in res:
        lines.append(f"當前模型適配（{res['model_fit']['status']}）：{res['model_fit']['message']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="評估提示詞難度（L1–L4）並推薦對應的 Claude / Gemini / OpenAI 模型與思考檔位。"
    )
    parser.add_argument("prompt", nargs="*", help="要評估的提示詞文字")
    parser.add_argument("--stdin", action="store_true", help="從標準輸入讀取提示詞")
    parser.add_argument("--json", action="store_true", help="輸出 JSON 格式")
    parser.add_argument("--current-model", default=None, help="目前對話使用的模型名稱（選填，用於錯配提醒）")
    args = parser.parse_args(argv)

    if args.stdin:
        text = sys.stdin.read()
    elif args.prompt:
        text = " ".join(args.prompt)
    else:
        if not sys.stdin.isatty():
            text = sys.stdin.read()
        else:
            parser.error("請提供提示詞文字，或使用 --stdin 從標準輸入傳入。")
            return 2

    res = evaluate_prompt(text, current_model=args.current_model)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(format_human(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
