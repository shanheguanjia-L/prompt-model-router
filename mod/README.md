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

分級模型與各級要用的模型在 mod 的設定畫面改，預設 Low／Medium 用 `sonnet`，High／Extra High 用 `opus`。用系列名稱時，出新版不必改設定。

## 換模型的規則

新對話第一題可以換輕或換重，之後只往上換。接回來的舊對話、你自己改過模型、回合出錯時，不再自動換。子代理不受影響。中途換模型會讓前面的內容重新讀一次，會多花額度。

## 會送出什麼

每題多呼叫一次分級模型，走你目前的登入，內容是本題（最多 6,000 字）、最近三則提示詞和上一次回覆結尾。這會花一點時間與額度。mod 不把提示詞寫入磁碟。

## 限制

- 沒有搬離線關鍵字規則和高風險保底。分級失敗時，這一題就不調整。
- `max` 推理等級不會被降下來。
- 只在 Claude Code 2.1.355（Linux）實測過。`/clear` 之後、技能指令、很長的對話中途換模型，還沒實測。
- Codex、Gemini 不適用這個 mod，見[自動分流](../docs/auto.zh-TW.md)。

---

**English:** A Claude Code mod that rates each prompt and sets that turn's reasoning effort, optionally switching the model (`/pmr model on`, off by default; upward-only after the first turn). Rating is one extra model call on your own login, sending the prompt, your last three prompts and the tail of the last reply. Tested on Claude Code 2.1.355 (Linux) only.
