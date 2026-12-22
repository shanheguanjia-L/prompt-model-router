# 三個版本：Claude、Codex、Gemini

[English](three.md) · [自動分流的設定](auto.zh-TW.md) · [給 AI 的安裝步驟](ai-install.md)

三個版本做同一件事：每一題先用該工具自己的模型判斷難度，再設定這一題的推理等級（Low、Medium、High、Extra High）。會看前文：說「繼續」時沿用那件事的難度，上一題沒做好要重試時往上升一級。

## 共通用法

- 句首加 `[low]`、`[medium]`、`[high]`、`[xhigh]` 指定這一題的等級，加 `[manual]` 則不調整。
- 每題會多等約 2 秒，並多用一點額度來判斷難度。
- 自動換模型預設關閉。打開後，新對話的第一題可換輕或換重，之後只往上換，不往下。你自己改了模型就照你的。

## Claude

```sh
claude plugin install prompt-model-router --marketplace shanheguanjia-L/prompt-model-router
```

裝完照常用 `claude`。開關是 `/pmr on`、`/pmr off`。設定見 [mod 說明](../mod/README.md)。

## Codex

先裝好並登入官方 Codex CLI，再把 `codex` 換成 `pmr codex`：

```sh
pmr codex                          # 官方畫面，照常聊天
pmr codex -m gpt-6-sol "第一題"     # 參數照舊
pmr codex resume 對話編號
pmr codex exec "一次問完就結束"
```

**原理**：官方 Codex 可以用 `--remote` 連到另一個 Codex 後端。`pmr codex` 在官方畫面與官方後端之間轉交訊息，只改每一題的推理等級和模型欄位。登入由官方程式保管，這裡不讀。連線只開在本機，每次啟動都用新的隨機通行碼。

**限制**
- OpenAI 把這種連線方式標為實驗功能，Codex 改版可能讓它失效。失效時用回 `codex` 就好。
- Codex 會記住對話最後一題的等級與模型。之後改用一般的 `codex` 接續同一段對話，會從那個值開始。
- 接續舊對話時只調等級，不換模型。
- 選了 Ultra 之類的特殊檔位時照你的選擇，不調整。

## Gemini

### Google 帳號登入

先裝好並登入官方 Antigravity CLI（`agy`），再執行：

```sh
pmr gemini
pmr gemini -p "一次問完就結束"
```

會開一個簡單的聊天視窗，**不是官方畫面**。官方畫面目前沒有逐題調整的方法：2026-12-22 查到的掛勾文件，輸出欄位裡沒有模型或推理等級。所以改走 Antigravity 條款明文允許的 ACP 介面，登入由 `agy` 自己保管。

- `/new` 開新對話，`/exit` 離開，Ctrl+C 中斷回答。
- Gemini 要改檔案或執行指令時，依你在 Antigravity 的權限設定決定要不要問你。用 `-p` 時需要同意的動作一律不同意。
- 圖片、接續舊對話和其他斜線功能，請用官方畫面。
- 每 20 題會在 Antigravity 的對話清單多一段判斷難度用的對話。

### API 金鑰

設好環境變數 `GEMINI_API_KEY`，`pmr gemini` 會改開**官方畫面**：有 `agy` 就用 `agy`，沒有就用 `gemini`，參數照舊。它用兩者都支援的 `GOOGLE_GEMINI_BASE_URL` 讓請求先經過本機，改完再送到 Google。金鑰只送給 Google（或你原本設的網址）。

- 使用 `thinkingBudget` 的舊模型（例如 Gemini 2.5）不調整等級。
- 換模型只在 Hydrogen、Neon、Carbon 之間進行，其他模型維持原樣。

## 換模型

```sh
pmr switch on      # pmr codex 與 pmr gemini
```

| | Low | Medium | High | Extra High |
|---|---|---|---|---|
| Claude | Sonnet | Sonnet | Opus | Opus |
| Codex | Sol | Sol | Astra | Astra |
| Gemini | Hydrogen | Neon | Neon | Neon |

表內是系列名稱，會自動挑清單上最新的版本。可在[設定檔](auto.zh-TW.md#2-自動換模型)改。Claude 版在外掛選項 `switchModel` 打開。

## 測過什麼

2026-12-22 在 Linux 上實測：

| 版本 | 方式 | 結果 |
|---|---|---|
| Codex 0.178.0、0.179.0 | 真登入，官方畫面與 `exec` | 簡單題 Sol／Low，證明題 Astra／Extra High，與 Codex 自己的對話紀錄一致；中斷回答、執行指令前的同意畫面正常 |
| Antigravity 1.6.2 | 真登入，聊天視窗 | 簡單題 Hydrogen／Low，除錯題 Neon／High，能建立檔案 |
| Antigravity 1.6.2、Gemini CLI 0.74.1 | 官方畫面，**假的** Gemini 服務 | 送出的模型與等級正確，標籤沒有混入送回的歷史 |
| Claude Code | 真登入，官方畫面 | 見 [mod 說明](../mod/README.md) |

還沒測：用真的 Gemini API 金鑰、Mac 與 Windows。
