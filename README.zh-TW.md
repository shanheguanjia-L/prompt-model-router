# prompt-model-router

本機執行、零外部相依的 Python 提示詞路由工具。依任務需求分成四級，區分指令與素材，只對真正要求動作的高風險任務套用保底；目前模型適合任務時，Hook 保持靜默。

[英文主頁](README.md) · [Orca](docs/integration/orca.md) · [設計說明](docs/zh-TW/design.md) · [整合說明](docs/integration/README.md) · [變更紀錄](CHANGELOG.md)

## 三個版本：Claude、Codex、Gemini

看懂每一題有多難，自動調整推理等級；打開開關後，也會自動換模型。難度由該工具自己的模型判斷，用你原本的登入。回覆開頭會標出這題實際用的等級。

| 版本 | 怎麼用 | 畫面 |
|---|---|---|
| Claude | `claude plugin install prompt-model-router --marketplace shanheguanjia-L/prompt-model-router`，之後照常用 `claude` | 官方 Claude Code |
| Codex | 把 `codex` 改成 `pmr codex`，後面的參數照舊 | 官方 Codex |
| Gemini（Google 帳號） | `pmr gemini` | 簡單的聊天視窗，經官方 ACP 介面 |
| Gemini（API 金鑰） | 設好 `GEMINI_API_KEY`，執行 `pmr gemini` | 官方 Antigravity CLI 或 Gemini CLI |

自動換模型預設關閉：Claude 在外掛設定打開，Codex 與 Gemini 執行 `pmr switch on`。細節與限制見[三個版本](docs/three.zh-TW.md)。

## 不熟電腦？讓你的 AI 幫你裝

把這句話貼給能操作電腦的 AI（例如 Claude Code、Codex、Antigravity）：

> 請讀 https://github.com/shanheguanjia-L/prompt-model-router/blob/main/docs/ai-install.md ，照著幫我裝好，裝完用白話告訴我結果。

你只需要回答問題。需要金鑰時由你自己貼在 AI 工具的設定裡，不要貼在對話中。

## 推理等級預覽

`pmr effort` 可以在本機判斷一題需要的推理等級，再按可選上限調整。例如「除錯偶發死鎖」建議 Extra High，若模型只到 High，會同時列出兩個值。[Orca 選用整合](docs/integration/orca.md) 可在 macOS、Windows 和 Linux 原生聊天自動選檔並顯示已確認的代理設定。

## 自動分流（選用）

在 Orca 聊天中可以看前文判斷難度、用你指定的分級器、自動換模型。分級器可接 Claude Code 登入、API 金鑰、任何 OpenAI 相容服務或你自己的程式，其他工具可呼叫 `pmr route`。分級器和換模型預設都關閉。詳見[自動分流](docs/auto.zh-TW.md)。

## 執行需求

Python 3.10 以上。核心路由、打包、單元測試與評測只使用標準函式庫，不需要 API 金鑰、模型下載或網路服務。選用的 Orca 整合另需 Node.js，隔離驗收會下載測試環境。

## 安裝

在本機產生 wheel 與獨立 zipapp：

```sh
python3 build_backend.py
python3 -m venv /tmp/pmr
/tmp/pmr/bin/python -m pip install --no-index dist/prompt_model_router-2.1.0-py3-none-any.whl
/tmp/pmr/bin/pmr --version
python3 dist/pmr.pyz --version
```

也支援 `pip install .`，建置後端完全使用標準函式庫。已安裝 pipx 的環境可直接用 pipx 安裝產生的 wheel。

## 命令列

```sh
pmr effort "除錯偶發死鎖" --supported low,medium,high --json
pmr classify "把函式重新命名，並更新測試" --json
pmr classify "翻譯附上的版本說明" --lang zh-TW
pmr classify --stdin --json < prompt.txt
pmr models list --json
pmr models resolve "gemini-2.5-pro" --explain
pmr hook --test "撰寫 migration 刪除舊欄位" --model claude-sonnet
pmr eval --golden tests/golden --report out/eval.json --stats
```

`python -m prompt_model_router` 提供相同指令。參數錯誤回傳結束碼 2。JSON 帶有 `schema_version: "2.0"` 與 `router_version`；完整結構見 [JSON Schema](schema/result.v2.json)。

## Python SDK

```python
from prompt_model_router import evaluate, resolve_model, __version__

result = evaluate("把函式重新命名，並更新測試", lang="zh-TW")
print(result.level)
print(result.to_dict())
print(resolve_model("my-local-model:32b"))
```

`evaluate(prompt, *, current_model=None, lang="auto", domain="auto", registry=None, override_level=None, vendors=None)` 回傳 dataclass。同樣選項下，字典與 CLI JSON 一致。人工覆核不能降低已命中的風險保底；遭拒時會在 `warnings` 記錄原因。

## 分級原則

L1 是機械轉換與名詞概念；L2 是一般實作與寫作；L3 是深度推理及高風險動作；L4 是偶發併發錯誤，以及跨系統、多租戶或不停機的高風險變更。

六個場景為 `coding`、`writing`、`analysis`、`business_legal`、`product_design`、`general`。輸出介面支援英文、繁體中文、簡體中文與日文。自動語言偵測以指令段為準，無法判斷時使用英文。

定義、翻譯、摘要與格式轉換不觸發保底。貼上的程式碼、引文與參考內容，不會讓文件任務被誤認成高風險實作。只有指令明確要求對素材進行高風險動作時，素材才可提供保底證據。

分數與各維度是最終等級衍生的展示值，領域信心值是詞彙支持度而非校準機率；完整公式見[設計說明](docs/zh-TW/design.md)。

## 模型註冊表

內建[註冊表](src/prompt_model_router/data/models.json)含十一家廠商與本機模型，每級至少提供六家廠商。名稱經 NFKC 正規化後按 token 規則解析，完全一致優先，再比較相鄰 token 規則長度；不跳過版本數字，同優先級卻有不同等級時回傳未知。不認得的名稱回傳空 tier 與 `unknown` 狀態。

覆寫優先序為 `--registry` ＞ `PMR_REGISTRY` ＞ `~/.config/prompt-model-router/models.json` ＞ 內建資料。選中的覆寫檔依 `id` 合併；`{"id": "...", "disabled": true}` 可停用項目。壞檔會輸出一行警告並退回內建表。`--vendors anthropic,ollama` 可篩選推薦廠商。

未登錄的本機 `family:size` 依參數量分級：小於 10b 為 L1，10–40b 為 L2，大於 40b 為 L3。只有明確的註冊表規則能給 L4。工具不會連線本機模型伺服器。

表內項目代表路由政策，不是即時效能評測，也不保證設定檔名稱可直接作為廠商 API 模型 ID。`verified_at` 是本機政策審查日期；官方來源網址僅供參考，本次實作未連網核對。thinking、max、boost 等後綴可能表示路由設定檔。

## Hook 與相容性

保留 Claude Code `UserPromptSubmit` 與 Antigravity `PreInvocation` 原有 JSON 外層結構。在已知錯配或明示詢問模型時注入評估卡。模型未知但任務已觸發高風險保底或 L4 時，仍顯示中性的風險與建議等級提醒；一般未知模型任務與損壞輸入放行。評估卡不轉述提示詞；本機狀態只儲存雜湊，以嚴格權限保護，最多一百筆。

```sh
python3 scripts/classify.py --json --current-model claude-sonnet "把函式重新命名"
python3 scripts/hook.py --test "翻譯附上的說明" --model claude-sonnet
```

相容版分類器預設使用繁體中文；Hook 預設使用 `auto`。Claude 模型來源依序為 payload、transcript、明確設定的 `PMR_STATUSLINE_FILE`、`PMR_CURRENT_MODEL`；預設不讀取個人 statusline 檔。缺少輪次識別時，只在固定十分鐘時間窗內去重。保留既有 `--stdin`、`--json`、`--current-model`、`--test`、`--model`、`--platform` 參數。建立 `~/.config/prompt-model-router/off` 即可讓 Hook 靜默。五種 Agent 環境的設定見[整合範例](docs/integration/README.md)。

## 驗證

```sh
python3 -m unittest discover -s tests -v
pmr eval --golden tests/golden --report out/eval.json \
  --fail-under exact=0.85,within1=0.98,floor_recall=1.0,colloquial_fp=0,hook_silence=1.0
```

全部測試資料均為合成。評測包含各語言與場景準確率、保底召回、嚴重錯誤、口語誤報與 Hook 邊界。發布前仍須由驗收方執行獨立保留集。CI 包含 Python 3.10–3.13 搭配 Linux、macOS、Windows 共十二組，以及三組 Orca 整合測試。已公開的 60 題保留集重測僅通過 43 題。外部百題盲測仍未完成，詳見[變更紀錄](CHANGELOG.md)。

## 限制

本工具以明確語言規則進行確定性判斷，不能查證提示詞內的說法，也不會自行讀取指向的工作區。模糊任務仍需結合實際脈絡覆核，並守住已命中的保底。尚未驗證的外部條件見[已知發布限制](CHANGELOG.md)與本機驗收報告。

## 授權

MIT，見 [LICENSE](LICENSE)。
