# 自動分流：看前文、可替換分級器、自動換模型

[English](auto.md) · [Orca 安裝](integration/orca.md)

以下全部是選用功能。沒有設定檔時，內容不會離開你的電腦，也不會換你的模型。

## 快速開始

```sh
pmr config --init                 # 建立 ~/.config/prompt-model-router/auto.json
python3 scripts/orca/setup.py install --agent all --workspace /path/to/project
```

`--agent all` 會安裝找得到的代理，找不到的逐一回報。`PMR_CONFIG` 可指定設定檔位置。工作區裡的檔案不會被當成設定讀取，複製來的倉庫無法把你的提示詞導到別處。改完設定要開新聊天。

## 不用 Orca

Claude Code、Codex、Gemini 各有自己的版本，見[三個版本](three.zh-TW.md)。Claude 的 [mod](../mod/README.md) 不讀上面的 `auto.json`；`pmr codex` 與 `pmr gemini` 會讀。

## 本機轉接服務（`pmr serve`）

給沒有 Mods 的工具用。工具把 API 網址指到本機、模型填 `auto`，就逐題挑模型和推理等級。支援 chat completions、responses、messages 三種格式，不做格式轉換，上游要收得下工具送的格式。

在 `auto.json` 加：

```json
{"serve": {"upstream": "https://api.openai.com/v1",
           "levels": {"low": "你的小模型", "medium": "你的小模型", "high": "你的大模型", "xhigh": "你的大模型"}}}
```

然後 `pmr serve`（預設埠 8790）。工具的 API 網址填 `http://127.0.0.1:8790/v1`（要填完整路徑的工具填 `http://127.0.0.1:8790/v1/chat/completions`），模型填 `auto`。

| 欄位 | 預設 | 作用 |
|---|---|---|
| `levels` | 必填 | 各難度用哪個模型（名稱或物件），由 Low 到 Extra High 代表由弱到強 |
| `upstream` | OpenAI | 真正的模型服務 |
| `api_key_env` | 不設 | 不設就原樣轉送工具帶的金鑰。設了就改用這個環境變數，此時本機任何程式都能透過這個埠用你的金鑰 |
| `model` | `auto` | 虛擬名稱。填別的模型名稱時原樣轉送 |
| `effort` | `true` | 是否設定推理等級。上游拒收時依序退讓並記住 |
| `port` | 8790 | |

### 每個級別各自的服務與金鑰

級別可以寫成物件，指到不同服務。沒寫 `upstream` 的沿用上面那個。

```json
{"serve": {"upstream": "https://api.openai.com/v1",
           "levels": {
             "low":    {"model": "本機小模型", "upstream": "http://127.0.0.1:11434/v1"},
             "medium": "你的預設服務上的模型",
             "high":   {"model": "另一家的模型", "upstream": "https://example.com/v1", "api_key_env": "OTHER_API_KEY"},
             "xhigh":  {"model": "另一家的模型", "upstream": "https://example.com/v1", "api_key_env": "OTHER_API_KEY"}}}}
```

- 工具帶來的金鑰、cookie **只送給預設的 `upstream`**。指到別家的級別要自己寫 `api_key_env`，沒寫就不帶金鑰。
- 所有服務都要收得下工具送的格式。格式不同時用下一節的做法。
- 對話換到另一家時，前幾題的思考區塊會拿掉（別家簽發的內容新服務不收）。用回應編號接續的對話不跨服務。

### 各家自己的格式：前面接 LiteLLM

本工具不做格式轉換。要用只有自家格式的服務，讓 [LiteLLM](https://docs.litellm.ai/) 當上游：`pmr serve` 決定用哪個模型，LiteLLM 負責翻譯。`upstream` 填 LiteLLM 的 `/v1`，`levels` 填 LiteLLM 設定裡的 `model_name`。

2026-12-22 用 LiteLLM 1.114.2 接模擬的 Gemini 與 Ollama 原生接口實測，Codex CLI 與 Claude Code 都能走通。看到的限制：

- Gemini 不收 `xhigh`，會退到 `high`。
- Ollama 只收到「要不要思考」，Low 和 High 沒有差別。
- 直接送 Claude 格式、只帶 `output_config.effort` 時，Gemini 沒收到思考等級；Claude Code 實際送的請求有收到。

LiteLLM 發布過惡意版本（PyPI 的 1.82.7、1.82.8、1.107.0），2026-12 另有重大漏洞公告。安裝前先看它的[安全公告](https://github.com/BerriAI/litellm/security/advisories)，固定版本，只聽本機。

### 其他

- 分級用同一份設定的 `classifier`，預設是離線規則，不用另外的模型。
- 同一題的工具往返沿用同一個決定；同一段對話模型只往上換。狀態只放記憶體。
- 只聽 `127.0.0.1`，不寫入提示詞；標準錯誤輸出每題印一行難度與模型。
- 請用 API 金鑰。不要把訂閱方案的登入憑證經過它轉送。

已用模擬的上游實測的客戶端：Codex CLI 0.178.0、Claude Code 2.1.355、CodeBuddy Code 2.191.3。**沒有**接過真的模型服務，WorkBuddy 桌面版與其他工具也沒有測。

## 1. 選分級器

在設定檔寫 `classifier`，模型名稱由你決定。

| `type` | 用什麼 | 必填 | 選填 |
|---|---|---|---|
| `rules`（預設） | 離線關鍵字規則 | 無 | |
| `own`（`pmr codex`、`pmr gemini` 的預設） | 聊天工具自己的小模型與登入。只有這兩個指令能用 | 無 | `model`、`timeout` |
| `claude-cli` | 已登入的 Claude Code | `model` | `executable`、`timeout` |
| `anthropic` | Anthropic API 金鑰 | `model` | `api_key_env`、`effort`、`url`、`timeout` |
| `openai` | 任何 OpenAI 相容服務，含本機模型 | `model` | `url`、`api_key_env`、`timeout` |
| `command` | 你自己的程式 | `command`（參數清單） | `timeout` |

```json
{"classifier": {"type": "claude-cli", "model": "sonnet"}}
{"classifier": {"type": "anthropic", "model": "claude-sonnet-5-6"}}
{"classifier": {"type": "openai", "model": "你的本機模型", "url": "http://localhost:11434/v1/chat/completions"}}
{"classifier": {"type": "command", "command": ["python3", "/path/to/my_classifier.py"]}}
```

改完設定先跑 `pmr config --test`。它實際呼叫一次分級器，接不上會直接報錯；聊天中則是默默退回規則。

`command` 程式從標準輸入讀 `{"system": ..., "input": ...}`，印出 1 到 4 的一個數字。任何錯誤、逾時（預設 8 秒）、拒答或其他輸出都退回離線規則。不接受 effort 欄位的 Anthropic 模型請設 `"effort": null`。

**隱私與費用。** `rules` 以外的方式，會把本題（最多 6,000 字）、最近三則提示詞和上一次回覆結尾送到該服務。聊天本身用別家模型時也一樣。用的是你自己的額度或帳單，每則訊息會多等一次呼叫的時間。本工具不寫入磁碟。

**條款。** `claude-cli` 用你自己的登入執行未修改的 Claude Code。Anthropic 的[法律頁面](https://code.claude.com/docs/en/legal-and-compliance)要求開發者使用 API 金鑰，沒有明講本機工具能不能這樣呼叫。請自行閱讀，有疑慮就用 `anthropic`。不要透過本工具分享你的登入。

## 2. 自動換模型

```json
{"switching": true}
```

新聊天第一則可以換成較輕或較強的模型，之後只往上換。接續的舊聊天不換。你自己改模型，或送 `[manual]` 開頭的訊息，該聊天就停止自動換。`[high]` 這類前綴只指定檔位，不換模型。

`ladder` 由弱到強列出模型系列，`levels` 指定各難度用哪個。同系列取清單中版本最新的，出新版不用改設定。也可寫完整代號。不在清單上的模型不會被動到。預設值見[這裡](../src/prompt_model_router/data/auto.json)。

```json
{"switching": true, "models": {"claude": {"levels": {"low": "haiku", "medium": "sonnet", "high": "opus", "xhigh": "fable"}}}}
```

## 3. 接上你自己的工具

`pmr route` 從標準輸入收一個 JSON。把回傳的 `state` 帶進下一次。state 含最近三則提示詞，要不要保存由你決定。

```sh
echo '{"prompt": "排查偶發死結", "agent": "claude", "current_model": "claude-opus-5-6",
       "available_models": ["claude-sonnet-5-6", "claude-opus-5-6"]}' | pmr route
```

回傳 `level`、`effort`、`model`、`reason`、`manual`、`state`。選填欄位有 `supported`（宿主接受的檔位）和 `reply`（上一次回覆結尾）。`agent` 對應 `models` 下的表，可以加你自己的名稱。Python 直接呼叫 `prompt_model_router.route.route(request, settings)`。

## 4. 考你的分級器

```sh
pmr exam examples/exam-80.json
pmr exam my-cases.json            # [{"prompt": "...", "level": "low", "history": [], "reply": ""}]
```

信任某個模型之前，先用你自己的題目考它。2026-12-22 用 `claude-cli` 與 Claude Sonnet 5.6 各跑一次：

| 題目 | 離線規則 | Sonnet 分級 |
|---|---|---|
| `exam-80.json`，完全一致／差一級內 | 80 題中 31／51 | 80 題中 74／80 |
| 黃金集抽 60 題英文 | 60 題中 60／60 | 60 題中 55／60 |

80 題的題目和答案由模型撰寫，不是收集自使用者。黃金集是為離線規則寫的，對規則有利。兩組數字都不代表回答品質或省了多少錢。

## 標籤與限制

回覆開頭顯示推理等級，開啟換模型時一併顯示模型。`"language": "en"` 改用英文標籤，`pmr config --init` 會依系統語系挑選。接真模型的測試只在 Linux 做過。Antigravity 的 Gemini 要選有檔位的模型。Orca 或代理更新可能讓接法失效。
