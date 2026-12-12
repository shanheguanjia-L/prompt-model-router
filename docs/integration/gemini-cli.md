# Gemini CLI

Use a local skill command or shell task to obtain a JSON assessment:

透過本機 Skill 指令或 shell 工作取得 JSON 評估：

```sh
pmr classify --stdin --json --current-model gemini-pro < prompt.txt
```

Read `model_fit` and `recommendations` in the current workflow. Antigravity's `PreInvocation` output is specific to that platform and should not be assumed to be a native Gemini CLI payload.

在目前工作流程讀取 `model_fit` 與 `recommendations`。Antigravity 的 `PreInvocation` 輸出屬該平台專用，不應直接假設是 Gemini CLI 原生 payload。
