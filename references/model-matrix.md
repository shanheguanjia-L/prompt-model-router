> 此文件保留 v1 歷史設計，不代表 v2 規則。v2 請見 [模型註冊表](../src/prompt_model_router/data/models.json)。

# 三家主力模型與思考強度對照表（Model Matrix）

這張表將任務難度等級（`L1`–`L4`）對應到 **Claude**、**Gemini / Antigravity**、**OpenAI / Codex** 三家主力模型家族與思考強度（Thinking / Reasoning Effort）檔位。當廠商推出新一代模型時，只需更新此表，無須改動主流程。

## 一、四級對照總表

| 等級 | 定位 | Claude 系列 | Gemini / Antigravity | OpenAI / Codex | 思考／推理強度 | Subagent `Model` 參數 |
|---|---|---|---|---|---|---|
| **L1 輕量快篩** | 機械轉換、純翻譯、格式整理、單純語法查詢 | **Haiku**（關閉 Extended Thinking） | **Flash-Lite** | **mini / nano** 級（如 GPT-4.1-mini / GPT-5-mini） | 關閉 / Minimal | `flash_lite`（或 Haiku subagent） |
| **L2 日常主力** | 單檔功能實作、明確步驟修 bug、寫單元測試、一般程式碼解說 | **Sonnet**（一般模式） | **Flash**（Thinking: Low / Medium） | **標準主力**（GPT 主線 / Codex Low-Med） | Low / Medium | `flash`（或 Sonnet subagent） |
| **L3 深度推理** | 跨模組重構（3+ 檔）、未知根因除錯、資料表與 API 設計、**高風險保底任務** | **Sonnet（開 Extended Thinking）** 或 **Opus** | **Pro**（Thinking: Medium / High） | **高階推理 o 系列** / Codex High | Medium / High | `pro`（或 Opus subagent） |
| **L4 極限架構** | 從零系統架構、間歇性高併發／死鎖、跨服務不停機帳務與資安遷移、多方案深水區權衡 | **Opus（Extended Thinking High）** | **Pro（Thinking: High / Boost）** | **Pro / 高階推理（reasoning: high / max）** | High / Max | `pro`（或主對話切頂級模型＋ `/plan` / `/boost`） |

---

## 二、何時手動升一檔（Upgrade Triggers）

即使腳本基準分落在 `L2`，只要在工作區觀察到以下任一情況，應手動上調至 `L3` 或 `L4`：

1. **單一檔案超大或高度耦合**：目標檔案超過 600 行，或被 5 個以上模組直接引用。
2. **沒有既有測試保護**：改動核心商業邏輯，但專案該區塊完全沒有單元或整合測試可抓漏。
3. **連續兩輪重試失敗**：在 `L2` 模型上修同一個問題已失敗 2 次（代表問題存在隱性假設錯誤，繼續用同級模型重試只會浪費更多 token，應直接升檔）。
4. **隱藏測試／對抗環境**：涉及沙箱隔離、權限邊界或不可見驗收測試。

## 三、何時可以安心降檔省額度（Downgrade Triggers）

1. **規格與步驟已完全鎖定**：已先用 `L3`/`L4` 模型寫好精確到函式簽章與測試案例的實作計畫（Implementation Plan），後續照表操課的單純搬磚步驟可交給 `L2`（Sonnet / Flash）執行。
2. **純批量格式加工**：雖然輸入文字很長（例如貼了 300 行日誌或 CSV），但動作只是提取欄位、遮蔽固定格式字串或翻譯，不涉及邏輯推導，維持 `L1` 或 `L2` 即可。
