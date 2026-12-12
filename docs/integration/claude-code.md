# Claude Code

Add a local `UserPromptSubmit` command hook to the agent settings:

在 Agent 設定中加入本機 `UserPromptSubmit` 指令：

```json
{"hooks":{"UserPromptSubmit":[{"hooks":[{"type":"command","command":"python3 /path/to/prompt-model-router/scripts/hook.py"}]}]}}
```

The command accepts `prompt`, `model`, `session_id`, and `hook_event_name` in JSON. A card is returned through `hookSpecificOutput.additionalContext`; silence is empty standard output.

指令接受含 `prompt`、`model`、`session_id`、`hook_event_name` 的 JSON。評估卡位於 `hookSpecificOutput.additionalContext`；靜默時 stdout 為空。
