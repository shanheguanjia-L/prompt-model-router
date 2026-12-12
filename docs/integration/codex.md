# Codex

Use the SDK or a local skill command before a task. This project does not assume that Codex supports the Claude Code or Antigravity hook envelope.

執行任務前可由 Skill 呼叫本機 CLI 或 SDK；本專案不假設 Codex 支援其他平台的 Hook 結構。

```sh
pmr classify --stdin --json --current-model gpt-4o < prompt.txt
```

A workspace instruction can ask the agent to evaluate a supplied prompt and read `level`, `model_fit`, and `recommendations` before choosing its own execution strategy. The router itself does not switch models.

工作區規則可要求 Agent 先評估，再依 `level`、`model_fit`、`recommendations` 選擇執行方式。路由工具本身不切換模型。
