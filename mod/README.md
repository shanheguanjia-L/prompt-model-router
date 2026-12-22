# prompt-model-router：Claude Code mod

每送出一題，先判斷難度，再把這一題的推理等級調成 Low／Medium／High／Extra High。可以選擇一併換模型。終端機版 Claude Code 就能用，不需要 Python 或另外的 API 金鑰。

## 安裝

```
/plugin install prompt-model-router --marketplace shanheguanjia-L/prompt-model-router
```

從原始碼試用：`claude --plugin-dir mod`

## 使用

| 指令 | 作用 |
|---|---|
| `/pmr` | 看目前狀態 |
| `/pmr off`、`/pmr on` | 關掉、打開自動調整 |
| `/pmr model on`、`/pmr model off` | 打開、關掉自動換模型（預設關） |

單題覆蓋：訊息開頭加 `[low]` `[medium]` `[high]` `[xhigh]` 指定等級，`[manual]` 代表這題照你自己的設定（同時停止這段對話的換模型）。

## 模型名稱

在 mod 的設定畫面改。四格都留空就用 Claude 預設：Low／Medium 用 `sonnet`，High／Extra High 用 `opus`。用系列名稱時，出新版不必改設定。

填了任何一格就完全照你填的，沒填的級別沿用前一級，由 Low 到 Extra High 代表由弱到強。要填你的工具切換模型時認得的完整代號。

分級模型留空時用 Medium 那一級；呼叫不成功就改用目前對話的模型，並記住能用的那個。`/pmr` 會顯示實際用的是哪個，以及最近一次失敗原因。

## CodeBuddy Code

同一個 mod 在 CodeBuddy Code 2.191.3 驗證通過。自訂模型要填 `custom-local:名稱`，例如：

| 欄位 | 值 |
|---|---|
| Low、Medium | `custom-local:你的小模型` |
| High、Extra High | `custom-local:你的大模型` |

實測範圍是一次性模式（`codebuddy -p --plugin-dir mod`）接模擬的模型服務：推理等級與換模型都有生效。CodeBuddy 內建模型（要登入）、互動畫面和 `/pmr` 指令沒有測到；一次性模式下 `/pmr` 會被當成一般訊息送出。自訂模型上我看到 Extra High 送出時是 `high`。

## 換模型的規則

新對話第一題可以換輕或換重，之後只往上換。接回來的舊對話、你自己改過模型、回合出錯時，不再自動換。子代理不受影響。中途換模型會讓前面的內容重新讀一次，會多花額度。

## 會送出什麼

每題多呼叫一次分級模型，走你目前的登入，內容是本題（最多 6,000 字）、最近三則提示詞和上一次回覆結尾。這會花一點時間與額度。mod 不把提示詞寫入磁碟。

## 限制

- 沒有搬離線關鍵字規則和高風險保底。分級失敗時，這一題就不調整。
- `max` 推理等級不會被降下來。
- Claude Code 只在 2.1.355（Linux）實測過。`/clear` 之後、技能指令、很長的對話中途換模型，還沒實測。
- 沒有 Mods 的工具（Codex、WorkBuddy 等）不適用這個 mod，改用[本機轉接服務](../docs/auto.zh-TW.md)。

---

**English:** A Claude Code mod that rates each prompt and sets that turn's reasoning effort, optionally switching the model (`/pmr model on`, off by default; upward-only after the first turn). Rating is one extra model call on your own login, sending the prompt, your last three prompts and the tail of the last reply. Model names are configurable. Tested on Claude Code 2.1.355 and, in headless mode against a mock model server, CodeBuddy Code 2.191.3 (Linux).
