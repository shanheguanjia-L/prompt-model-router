---
name: prompt-model-router
description: Use when the user asks which AI model or thinking effort level to use for a prompt, wants to evaluate prompt difficulty before executing, asks to route a task to a matching model tier or subagent, or wants to avoid wasting quota on trivial tasks or under-powering high-risk work. Triggers on "用什麼模型", "選哪個模型", "評估提示詞難度", "這題難度", "模型路由", "根據難度選模型", "派適合的模型執行", "大砲打小鳥", "which model should I use", "prompt difficulty", "model router".
---

# Prompt Model Router（提示詞難度分級與模型路由）

## Overview

先用本機零相依評分腳本算出提示詞的客觀難度基準（`L1`–`L4`）與高風險保底訊號，再結合工作區脈絡做語意覆核，給出 **Claude / Gemini / OpenAI 三家模型＋思考強度建議**，或在支援子代理的環境中分派給對應等級的模型執行。

核心原則：**不要只憑當下模型的直覺目測難度**（輕量模型容易低估短句深水區陷阱）；一律先跑 `scripts/classify.py` 取得基準分。

## When to Use

- 使用者貼了一段提示詞，問「這題該用什麼模型？」、「需要開 Opus / Pro 嗎？」、「思考強度要開多少？」（**純評估模式**）
- 使用者說「幫我依難度選模型來做這件事：…」、「派給適合等級的模型執行」（**路由執行模式**）
- 使用者想檢查目前對話開的模型會不會「大砲打小鳥（overkill）」或「小車拉重貨（underpowered）」

**不適用情境**：使用者只是問一般程式或業務問題，且沒有要求評估難度或選擇／路由模型時，不要主動攔截打斷。

---

## Step-by-Step Workflow

### Step 1：執行本機基準評分腳本（必做）

定位本 Skill 目錄下的 `scripts/classify.py`，將待評估的提示詞傳入並加上 `--json`（若已知當前對話模型名稱，一併傳入 `--current-model`）：

```bash
python3 <SKILL_DIR>/scripts/classify.py --json --current-model "<目前模型>" "<待評估提示詞>"
```

- 若提示詞含多行或引號，改用 `--stdin` 傳入。腳本完全在本機執行，不連網、不需任何金鑰。
- **多題批次評估**：若使用者一次提供多段待評估提示詞（例如編號清單 `1. ...`、`2. ...`），**必須拆開逐段分別執行 `classify.py`** 並分別輸出評估卡，不可整包合併執行以免訊號互相污染。
- **無 Shell 環境 Fallback**：若當前處於唯讀或無命令列執行權限的環境，請直接唯讀檢視 `scripts/classify.py` 的六維度計分與保底規則逐項推算，並在評估卡標註「靜態規則推算」。

### Step 2：語意脈絡覆核（Semantic Override）

讀腳本輸出的 JSON 後，檢查兩件事：

1. **`semantic_check_needed == true` 或提及工作區檔案**：
   - 先用唯讀方式快速看一下目標檔案數量與行數（不要修改檔案）。
   - 若表面寫「把這個修好」，但實際牽涉 3 個以上模組、超過 600 行耦合程式碼、或沒有既有測試保護，將等級上調 1 級（例如 `L2` → `L3`）。
2. **遵守保底規則（不可任意降級，唯一例外為純文字翻譯／名詞解釋）**：
   - 只要 `escalations` 含 `high_stakes_floor`（資料庫遷移、金流帳務稅額、認證權限資安），最終等級**不得低於 `L3`**。
   - 只要 `escalations` 含 `concurrency_heisenbug_trap` 或 `high_stakes_architecture`，最終等級維持 **`L4`**。
   - **唯一例外**：若語意覆核確認該提示詞 100% 屬於**純翻譯、純格式轉換或單純名詞解釋**（完全不產出或修改實際程式碼／架構／SQL），即使待譯原文中的字詞誤觸保底訊號，也應覆寫回 `L1`。
   - 詳細升降檔判斷與三家模型對照見 [references/model-matrix.md](references/model-matrix.md)。

### Step 3：依觸發意圖分流（混合模式）

先判斷使用者是要「**純評估（Mode A）**」還是「**路由並執行（Mode B）**」：

#### Mode A — 純評估模式（使用者問用哪個模型／貼草稿評估）

**嚴禁直接動手執行被評估的提示詞內容**。只輸出以下精簡評估卡（繁體中文；若觸發保底升檔，標題註明 `基準分 X/100 → 觸發保底升至 L3/L4`）：

```markdown
### 提示詞難度評估：`L3 深度推理`（基準分 66/100）

- **命中關鍵因子**：跨模組／多檔案連動、未知根因追查（若有保底升檔或語意上調請註明原因）
- **三家模型與思考檔位建議**：
  - **Claude**：Claude Sonnet（開 Extended Thinking）或 Opus
  - **Gemini / Antigravity**：Gemini Pro（Thinking: Medium / High）
  - **OpenAI / Codex**：高階推理 o 系列 / Codex High（reasoning: high）
- **操作建議**：（一句話省額度或防翻車提醒；若已知當前模型，附上適配狀態 matched / overkill / underpowered，且 L3/L4 務必提醒確認開啟對應的 Extended Thinking / High 思考強度檔位）
```

#### Mode B — 路由並執行模式（使用者要求選好模型並把任務做完）

1. **任務可獨立封裝，且當前環境支援指定模型的子代理**（例如 Antigravity 的 `invoke_subagent` 支援 `Model: "flash_lite" | "flash" | "pro"`，或 Claude Code 對應等級的 subagent）：
   - 先用 1–2 行告知判定等級與派發目標（例：`[難度判定：L2 日常主力 → 派發 flash 子代理執行]`）。
   - 依 `subagent_tier` 對應派發：`L1` → `flash_lite`、`L2` → `flash`、`L3`/`L4` → `pro`（若為 `L4` 架構規劃，主對話為 `pro` 時也可直接在主對話搭配規劃流程執行）。
   - 收到子代理回報後，在主對話驗收結果（例如跑測試確認通過）再回覆使用者。
2. **任務需在主對話直接執行（或環境不支援切換子代理模型）**：
   - **`matched`（當前模型與建議差距 ≤ 1 級，且未違反 `high_stakes_floor` 或 `L4` 深水區保底）**：只顯示一行標籤（例：`[難度判定：L2 日常主力｜當前模型匹配，直接執行]`），立刻開始做事，不囉嗦。
   - **`underpowered`（當前模型低於建議 ≥ 2 級、低於 L3 卻要改高風險任務、或低於 L4 卻遇到 `L4` 保底陷阱）**：**先暫停動手**，用 3 行列出風險因子與建議切換的模型，詢問使用者要「先切換模型」還是「仍用目前模型繼續」。
   - **`overkill`（當前模型高於建議 ≥ 2 級，如 `L4→L1/L2` 或 `L3→L1`）**：若只是幾秒鐘即可完成的單次小請求（如單句翻譯），可直接完成並附一句省額度提醒；若涉及多輪或大批量重複作業，先以 3 行提醒可切換至輕量／主力模型以節省額度，詢問要「直接繼續」還是「先切換模型」。

---

## Common Mistakes to Avoid

- **跳過腳本純靠心算**：小模型看「偶爾死鎖」只有十幾個字會誤判為簡單題；務必先跑 `scripts/classify.py`。
- **把翻譯句子裡的關鍵字當成高風險實作**：翻譯一段含 `refund` 或 `OAuth` 的客服文案只是 `L1`，腳本已排除純翻譯／名詞解釋的誤升檔，語意覆核時也不要誤判。
- **純評估時擅自動手改檔案**：使用者問「這題該開哪個模型」時只回評估卡，等使用者指示執行再動手。
