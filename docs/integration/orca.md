# Orca 原生聊天的推理等級

在同一個聊天分頁問「翻譯成英文」和「排查多執行緒偶發的競態條件」，前者通常會選 Low，後者會建議 Extra High。你選的模型維持不變。介面會在可核對的回覆開頭顯示 **推理等級｜High** 這類標籤。

## 先在本機試算

使用 Python 3.10 以上版本，在原始碼根目錄執行。這一步只做分類，不會啟動代理、呼叫模型或修改 Orca。

```sh
python3 build_backend.py
python3 dist/pmr.pyz effort "除錯偶發死鎖" --supported low,medium,high --json
```

```json
{
  "target": "xhigh",
  "selected": "high",
  "source": "auto",
  "limited": true,
  "floor_applied": false
}
```

- `target` 是提示詞需要的檔位。L1、L2、L3、L4 依序對應 low、medium、high、xhigh。
- `selected` 是選項中不高於建議的最高檔。沒有適合的選項就傳回 `null`，純文字輸出為 `keep`。省略 `--supported` 時預覽假設四檔都能選，傳入空字串可模擬完全不支援。
- `limited` 表示可用檔位達不到目標。`floor_applied` 表示明確指定的低檔被原有風險下限調高。硬體或模型上限仍可能讓實際設定低於需求。
- `source` 區分自動、承接上一題、明確指定、手動和略過。預覽結果只代表建議。命令列不儲存上一題，承接時可加 `--previous high`。

安裝 wheel 後可以用 `pmr effort` 或 Python 函式。把同一對話的前一檔位傳給函式即可，呼叫端需自行區分不同分頁。

```python
from prompt_model_router import choose_effort

choice = choose_effort("繼續", previous="high", supported=["low", "medium", "high"])
assert choice.selected == "high"
```

## 接到 Orca

**實驗功能，支援 macOS、Windows 和 Linux。** 需要此版本的原始碼或原始碼封存檔、長期保留的 Python 3.10 以上環境、Node.js 18 以上、正在執行的本機 Orca 和你要使用的代理。只安裝 wheel 或單獨下載 pmr.pyz 即可試算，安裝器另外放在原始碼的 `scripts/orca`。整合使用 Orca 內部啟動設定介面，版本升級後請先複驗。此處只處理目前電腦的本機 Orca，不使用遠端配對。

在原始碼根目錄執行。以下指令適用於 macOS 和 Linux。將 `--workspace` 改成你要啟用的專案目錄，可重複指定。會包含子目錄，符號連結依實際位置比對。避免指定整個家目錄。

```sh
python3 scripts/orca/setup.py plan --agent codex --workspace "$HOME/projects/demo"
python3 scripts/orca/setup.py install --agent codex --workspace "$HOME/projects/demo"
python3 scripts/orca/setup.py status --agent codex
```

Windows 在 PowerShell 使用原生 Python。需要 Windows 內建 .NET Framework 4 的 `csc.exe` 在安裝時建立本機啟動器，無需 WSL。若電腦沒有 `py`，可用已安裝的 `python` 代替 `py -3`。

```powershell
py -3 scripts/orca/setup.py plan --agent codex --workspace "$HOME\projects\demo"
py -3 scripts/orca/setup.py install --agent codex --workspace "$HOME\projects\demo"
py -3 scripts/orca/setup.py status --agent codex
```

`plan` 只列出路徑與代理。確認後逐一安裝需要的入口，再開新分頁。安裝時不會向聊天框代送測試訊息。

| `--agent` | 原程式 | 核對來源 |
| --- | --- | --- |
| `codex` | `codex` | 以對話與回合識別碼核對本機的 `turn_context.effort` |
| `claude` | `claude` | 同一個 Claude Code 行程的 `get_settings` 回覆所列 `applied.effort` |
| `antigravity` | `agy` | 同一個 ACP 對話的 `thought_level.currentValue`，含支援的 Gemini 和 Claude |

找不到原程式時，用 `--executable` 指定絕對路徑。Orca 若安裝在其他位置，用 `--client` 指定該安裝版本自帶的 `out/cli/runtime/client.js`。Windows 可指定原廠 `.exe`。若 Codex 或 Claude Code 由 npm 安裝，安裝器會核對相鄰套件名稱和入口，直接啟動 Node.js 或原廠執行檔。其他批次檔需改用原廠執行檔。

| 系統 | 自動搜尋的常見安裝位置 | 本機入口目錄 |
| --- | --- | --- |
| macOS | `/Applications/Orca.app` 或 `~/Applications/Orca.app` | `~/Library/Application Support/prompt-model-router/orca` |
| Windows | `%LOCALAPPDATA%\Programs\Orca`、`%ProgramFiles%\Orca` 或 `%LOCALAPPDATA%\Orca` | `%LOCALAPPDATA%\prompt-model-router\orca` |
| Linux | `/opt/Orca` 或 `/usr/lib/orca` | `~/.local/share/prompt-model-router/orca` |

程式只會使用本機 Orca 的設定介面。非預設資料夾可用 `ORCA_USER_DATA_PATH` 指定。若安裝時需要 `--client`，後續查詢或移除也要帶入同一檔案。請只使用可信任的 Orca 版本和代理程式。

## 在聊天框使用

- 直接輸入提示詞即可。「繼續」沿用同一流程的上一檔。重新啟動代理後不保留這份記憶。
- 在訊息開頭加 `[high] ` 等中括號前綴可指定單題，加 `[手動] ` 或 `[manual] ` 沿用原設定。前綴會隨原文傳給代理。選檔不會變更權限或自動執行任務。
- 原生選單可能仍顯示初始設定。標籤顯示可核對的代理設定，不能推算實際用量、費用或回答品質。無法核對時顯示「未確認」。工具前後若各有一段文字，可能各自出現標籤。
- Gemini Orchestrator 沒有可調檔位。模型選項由代理當下回報。沒有選項、非原生聊天或超過處理大小的訊息可能直接沿用原值。結構化工具訊息不加標籤。

## 關閉與移除

下列指令以 Codex 為例，請換成安裝時的代理名稱。在 Windows 將 `python3` 換成 `py -3`。

```sh
python3 scripts/orca/setup.py off --agent codex
python3 scripts/orca/setup.py on --agent codex
python3 scripts/orca/setup.py remove --agent codex
```

`off` 暫停自動選檔，仍可顯示設定。`on` 恢復。全域的 `~/.config/prompt-model-router/off` 存在時仍暫停。`remove` 還原 Orca 啟動設定並保留舊分頁需要的檔案。確認已關閉該代理的舊分頁後，再執行下列清理指令。程式不會代為關閉或偵測分頁。Windows 會鎖住使用中的啟動器，若清理被拒，關閉舊分頁或重啟 Orca，再執行 `clean`。

```sh
python3 scripts/orca/setup.py clean --agent codex
```

若有額外檔案、原設定被其他人改動或無法讀回設定，先用 `status` 核對，保留使用者既有設定。更新版本或更換工作區時，先移除並清理，再用新版執行安裝。直接更新原始碼不會改到已安裝的副本。

## 資料與測試範圍

- 整合使用本機標準輸入與輸出轉送通訊，會經手聊天文字及工具事件，沒有另存提示詞或對話紀錄。代理仍按自己的設定與服務供應商通訊。敏感內容試算請使用 `--stdin`，避免留下命令列歷史。
- 安裝器將程式、原執行檔路徑及工作區清單存放在上表入口目錄下的個別代理資料夾。Codex 與 Claude 使用自訂啟動指令。Antigravity 只改該代理的 PATH，保留安裝當下的搜尋路徑，再由啟動程式移除自己的專用目錄。它會唯讀核對 Orca 本機預設設定檔中的該項 PATH。其他設定檔尚未驗證。已有衝突的自訂值時會停止。
- 以 Linux 的 Orca 1.4.302 做隔離測試，Codex 與 Claude Code 接本機模擬端點，Antigravity 由模擬 ACP 回覆。檢查傳送檔位、聊天標籤、手動選檔、暫停、恢復與還原。測試沒有評量雲端回答品質或桌面排版。
- 跨平台 CI 使用 Python 3.12 與 Node.js 24.22.3 執行 `python tools/orca/smoke.py`。僅測試會下載指定的 Orca 1.4.315 官方發行檔，核對 SHA-256 後取出對應平台的原生模組、CLI 和本機服務。測試使用暫存家目錄和離線代理，三個代理各跑九回合。Codex 與 Claude Code 以原生啟動器測通訊，Gemini 另經 Orca 的聊天介面送出。沒有連線到雲端模型，也不測試桌面視窗。

## 在自己的電腦驗收

下載正式版原始碼 ZIP 並解壓縮，確認已安裝 Python 3.10 以上版本和 `curl`。Windows 須有 .NET Framework 4。驗收使用暫存設定檔，不需先安裝路由器或登入模型帳號。

| 作業系統 | 從解壓縮後的專案根目錄執行 |
| --- | --- |
| macOS | 在終端機執行 `sh scripts/verify-orca.command` |
| Windows | 在檔案總管開啟 `scripts\verify-orca.cmd` |
| Linux | 在終端機執行 `python3 -X utf8 -u tools/orca/smoke.py` |

驗收會連線下載指定的 Orca 官方發行檔與清單。若系統沒有相符的 Node.js，另取官方 24.22.3 執行檔，只放在暫存目錄，依預先固定的 SHA-256 驗證。驗收過程不會更改系統 Node.js。結束後在 `out/` 可找到含 UTC 時間的 `orca-*.html`，不會自動上傳。

每個代理完成九回合及重啟後的設定核對、清理，報告才會顯示通過。即使本機環境測試通過，仍需另外在個人的 Orca 桌面分頁驗證實際模型、權限和畫面。可在已安裝的工作區開新聊天，分別送出「翻譯成英文」和「排查多執行緒偶發的競態條件」，核對回覆標籤是否符合該模型的檔位上限。此步驟會使用個人的模型服務。
