# Agent integration / Agent 整合

These examples call local scripts. Replace `/path/to/prompt-model-router` with the actual checkout. The wrapper must receive the platform's JSON payload on standard input. No model provider configuration or API access is required.

下列範例僅執行本機腳本。請把 `/path/to/prompt-model-router` 換成實際路徑；Hook 由平台透過標準輸入傳入 JSON，不需設定模型 API。

- [Orca 原生聊天自動選檔與回覆標籤](orca.md)（Linux 選用整合）
- [Claude Code](claude-code.md)
- [Antigravity](antigravity.md)
- [Codex](codex.md)
- [Cursor](cursor.md)
- [Gemini CLI](gemini-cli.md)

## Disable / 關閉

Create `~/.config/prompt-model-router/off` to silence all supported hooks. Remove that file to restore routing. Test configuration changes with synthetic prompts before enabling automatic invocation.

建立 `~/.config/prompt-model-router/off` 可關閉全部 Hook；刪除此檔即可恢復。自動執行前，先使用合成提示詞測試設定。
