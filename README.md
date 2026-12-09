# prompt-model-router（提示詞難度分級與模型路由 Skill）

一個跨 AI CLI（Antigravity、Claude Code、Codex）共用的 Agent Skill：根據提示詞的任務型態、波及範圍、推理深度、風險爆炸半徑、驗證難度與結構密度，判定難度等級（`L1`–`L4`），給出 **Claude / Gemini / OpenAI 三家模型與思考強度檔位建議**，並在支援子代理的環境中自動分派給對應等級的模型執行。

> English summary: An agent skill and zero-dependency Python classifier that scores prompt difficulty (`L1`–`L4`) across 6 engineering dimensions with hard-escalation floors for high-stakes tasks (DB migrations, auth/security, billing/tax, intermittent concurrency bugs). Recommends matching models and thinking effort across Claude, Gemini/Antigravity, and OpenAI/Codex, or dispatches subagents at the appropriate tier.

## 為什麼需要它

日常開著 AI 寫程式常遇到兩種錯配：

1. **大砲打小鳥（Overkill）**：只是翻譯文案、CSV 轉 JSON、查一行語法，卻開著頂級推理模型燒額度與等思考。
2. **小車拉重貨（Underpowered）**：提示詞只有短短一句「高併發下偶爾死鎖且無法重現」或「寫個 migration 刪舊欄位」，輕量模型容易低估爆炸半徑而直接動手翻車。

本工具採用**「本機零相依評分腳本 ＋ Agent 語意脈絡覆核」雙軌制**：先由 `scripts/classify.py` 算出客觀基準分與高風險保底訊號，再由 Agent 檢查工作區實際涉及的檔案耦合度後定案。

## 四級難度與三家模型對照

| 等級 | 分數 | 典型任務 | Claude | Gemini / Antigravity | OpenAI / Codex | 思考／推理檔位 |
|---|---|---|---|---|---|---|
| **L1 輕量快篩** | 0–24 | 純翻譯、格式轉換、正規表達式提取、單純語法／名詞查詢 | Haiku | Flash-Lite | mini / nano 級 | 關閉 / Minimal |
| **L2 日常主力** | 25–49 | 單檔功能實作、明確步驟修 bug、寫單元測試、程式碼解說 | Sonnet | Flash | 標準主力 (GPT 主線) | Low / Medium |
| **L3 深度推理** | 50–74 | 跨模組重構（3+ 檔）、未知根因追查、API／資料表設計、**高風險保底任務** | Sonnet (開思考) / Opus | Pro (Medium / High) | 高階推理 o 系列 / High | Medium / High |
| **L4 極限架構** | 75–100 | 從零系統架構、間歇性高併發／死鎖、不停機帳務與資安遷移 | Opus (Extended Thinking) | Pro (High / Boost) | Pro / 高階推理 (High / Max) | High / Max |

詳細升降檔時機見 [`references/model-matrix.md`](references/model-matrix.md)，設計規格見 [`docs/design.md`](docs/design.md)。

## 單獨當 CLI 使用

需要 `python3`（3.10 以上，只用標準函式庫，不連網、不需任何 API 金鑰）：

```bash
# 直接評估一句提示詞
python3 scripts/classify.py "高併發下偶爾會發生死鎖，而且重跑測試又不會穩定重現，幫我找出競爭條件"

# 輸出 JSON 並檢查與目前模型的適配度（matched / overkill / underpowered）
python3 scripts/classify.py --json --current-model claude-haiku "寫一個資料庫 migration 把舊欄位 drop 掉"

# 從標準輸入讀取多行提示詞
cat prompt.txt | python3 scripts/classify.py --stdin
```

## 安裝為全域 Skill

把本資料夾連結到本機共用 Skills 目錄後，Antigravity、Claude Code 與 Codex 即可自動載入：

```bash
ln -s "$(pwd)" ~/.agents/skills/prompt-model-router
ln -s ~/.agents/skills/prompt-model-router ~/.gemini/antigravity-cli/skills/prompt-model-router
ln -s ~/.agents/skills/prompt-model-router ~/.claude/skills/prompt-model-router
```

在對話中可以這樣觸發：
- **純評估**：「幫我評估這段提示詞要用什麼模型：`...`」
- **路由執行**：「根據這題的難度選適合的模型幫我執行：`...`」

## 全自動背景 Hook（不用打關鍵字、錯配才介入）

`scripts/hook.py` 同時支援 **Antigravity (`PreInvocation`)** 與 **Claude Code (`UserPromptSubmit`)**：

- **匹配或日常短句時完全安靜**：一般回答（「好」、「繼續」）或當前模型與任務難度相符時，不輸出任何東西、零額外 Token 消耗。
- **小車拉重貨（`underpowered`）**：自動指示主代理優先派發高階子代理（`pro` / `opus`），並在涉及高風險變更時提醒切換模型。
- **大砲打小鳥（`overkill`）**：自動指示大批量轉換委派給輕量子代理（`flash_lite` / `haiku`），單次短答順手完成並附一行省額度提醒。
- **隨時開關**：
  - 暫時關閉：`touch ~/.config/prompt_model_router_off`
  - 恢復開啟：`rm -f ~/.config/prompt_model_router_off`
- **本機測試 Hook 行為**：
  ```bash
  python3 scripts/hook.py --test "高併發下偶爾死鎖且無法重現，找出競爭條件" --model claude-haiku
  python3 scripts/hook.py --test "把這段英文翻成繁體中文：Release notes" --model "Gemini Pro (Boost)" --platform antigravity
  ```

## 測試

全部使用虛構提示詞案例、不連網：

```bash
python3 -m unittest discover -s tests -v
```

## 授權

MIT，見 [`LICENSE`](LICENSE)。
