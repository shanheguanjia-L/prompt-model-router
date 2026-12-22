# 給 AI 助理的安裝步驟

你正在替一位不熟電腦的人安裝 prompt-model-router。它會依每一題的難度，自動調整 AI 的推理等級，也可以自動換模型。指令由你執行，不要叫使用者自己打指令。你無法執行指令的話，直接告訴使用者：「我只能說明，不能動手。請改用能操作電腦的 AI，例如 Claude Code、Codex 或 Antigravity。」

## 規則

- 用使用者的語言，講白話。不要貼指令、路徑或錯誤原文，除非他問。
- **不要請使用者把金鑰、密碼貼到對話裡**，也不要讀出或顯示設定檔裡的金鑰。金鑰由他自己貼進他的 AI 工具的設定畫面。
- 付費、登入、註冊由使用者自己做。
- 改任何既有設定檔前先備份，並記住改了什麼。
- 每一步做完都確認結果。做不到就停下來說明，不要說成已完成。

## 1. 判斷走哪條路

先自己查，查不到再問使用者一題：「你平常用哪個 AI 工具？」

| 使用者想用在 | 走 |
|---|---|
| Claude Code | A |
| Codex（`codex`） | B |
| Gemini：Antigravity CLI（`agy`）或 Gemini CLI（`gemini`） | C |
| 其他可以自己填 API 網址和金鑰的工具 | D |
| 只能用帳號登入、不能改網址的工具 | 停。告訴他這個工具接不了，不要嘗試繞過登入 |

A、B、C 是主要的三個版本。使用者有好幾個工具時可以都裝。這些工具要先裝好、登入好；沒有登入就請使用者自己登入，再繼續。

## A. Claude Code

```sh
claude plugin install prompt-model-router --marketplace shanheguanjia-L/prompt-model-router -y
claude plugin list
```

你讀的是本機資料夾時，`--marketplace` 改填那個資料夾的路徑。清單裡看得到 `prompt-model-router` 且為啟用，才算裝好。安裝後提示有選項還沒設定是正常的，留空就用預設。

自動換模型預設關。先說明再問他要不要開：「難題自動換比較強的模型，會比較花額度。」要開就在安裝指令加 `--config switchModel=true`。

告訴使用者：
- 開一個新對話就會生效，下方狀態列會出現 `PMR Low` 這類字樣。
- 每一題會多花一點額度判斷難度。
- 想關掉就輸入 `/pmr off`，要打開輸入 `/pmr on`。

移除：`claude plugin uninstall prompt-model-router`。

## 安裝 `pmr`（B、C、D 都需要）

1. **找 Python 3.10 以上。** 沒有就先徵得使用者同意，再從 python.org 或系統的套件工具安裝。

2. **裝在獨立資料夾**，不動系統的 Python。Windows 的執行檔在 `venv\Scripts\`。

   ```sh
   python3 -m venv ~/.local/share/prompt-model-router/venv
   ~/.local/share/prompt-model-router/venv/bin/python -m pip install https://github.com/shanheguanjia-L/prompt-model-router/archive/refs/heads/main.zip
   ```

   你讀的是本機資料夾時，把網址換成那個資料夾的路徑。以下的 `pmr` 指 `~/.local/share/prompt-model-router/venv/bin/pmr`。

3. **讓使用者打得到 `pmr`**（B、C 需要）。先確認沒有別的程式叫 `pmr`，再放一個連結到使用者平常終端機找得到的資料夾，例如：

   ```sh
   ln -s ~/.local/share/prompt-model-router/venv/bin/pmr ~/.local/bin/pmr
   ```

   開一個新的終端機執行 `pmr --version` 確認。找不到就把那個資料夾加進使用者的 PATH（先備份設定檔）。

## B. Codex

確認能用，這會真的問一題：

```sh
pmr codex exec --skip-git-repo-check "1+1 等於多少？"
```

回答開頭出現「推理等級｜Low」這類標籤才算成功。

先說明再問使用者要不要自動換模型：「難題自動換比較強的模型，會比較花額度。」要開就執行 `pmr switch on`。

告訴使用者：
- 以後把 `codex` 換成 `pmr codex`，畫面和用法都一樣。
- 每一題會多等約 2 秒，多花一點額度判斷難度。
- 想回到原本的樣子，打 `codex` 就好。

## C. Gemini

確認能用，這會真的問一題：

```sh
pmr gemini -p "1+1 等於多少？"
```

回答開頭出現「推理等級｜Low」這類標籤才算成功。

- 用 Google 帳號登入：需要 Antigravity CLI（`agy`）。只有 `gemini` 的話，問使用者要不要改裝 `agy`。
- 有 `GEMINI_API_KEY`：`agy` 或 `gemini` 都可以。不要讀出金鑰的內容。

自動換模型的問法和指令與 B 相同。

告訴使用者：
- 以後打 `pmr gemini` 開始聊天。用 Google 帳號登入時，它是一個簡單的聊天視窗，不是官方畫面；要傳圖片或接續舊對話時用 `agy`。
- 每一題會多等約 2 秒，多花一點額度判斷難度。
- 不想用時，打 `agy` 或 `gemini` 就好。

移除 B、C：刪掉 `pmr` 連結和 `~/.local/share/prompt-model-router`。D 也有裝時，先做完 D 的移除。

## D. 可以填 API 網址的工具

1. **看工具目前的設定**：API 網址是什麼、用哪個模型。便宜的模型給簡單題，強的給難題，兩個都要是同一家服務實際有的名稱。先看工具的設定或服務的模型清單，再查那家的官方價目。查不到誰便宜誰強時，可以依名稱判斷，但要告訴使用者這是推測。

2. **寫設定、啟動、檢查：**

   ```sh
   pmr setup --upstream 原本的API網址 --low 便宜的模型 --high 強的模型
   pmr autostart on
   pmr check
   ```

   三個指令都要成功才往下走。`pmr autostart on` 回報 `"running": true` 才代表服務真的起來了；改過設定要再執行一次。

   網址填到 `/v1` 這一層，不含 `/chat/completions`。`pmr check` 會用白話說哪裡有問題、該怎麼辦。

3. **改工具的設定**（先備份）：網址改成 `http://127.0.0.1:8790/v1`，模型改成 `auto`，金鑰維持原本那把。工具要填完整路徑時，用 `http://127.0.0.1:8790/v1/chat/completions`。能新增一組模型就用新增的，保留原本那組當退路。

4. 請使用者在工具裡問一句話，再跑 `pmr check`。出現「最近一題成功」才算完成。

告訴使用者：這台電腦要開著它才會運作，重開機會自己啟動；不想用時，在工具裡選回原本的模型就好。

移除：先把工具的設定改回原樣，再執行 `pmr autostart off`，最後刪掉 `~/.local/share/prompt-model-router` 和 `pmr` 連結。順序反過來，工具會連不上。

需要跨公司混用模型或接特殊格式的服務，見[自動分流](auto.zh-TW.md)。

## 還沒驗證的部分

遇到這些情況要更仔細確認，並照實告訴使用者：B、C 只在 Linux 實測過，Gemini 還沒用真的 API 金鑰測過；Mac 與 Windows 的開機自動啟動只檢查過產生的檔案內容；轉接服務還沒接過真的付費模型服務。
