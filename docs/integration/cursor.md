# Cursor

Configure a task or command that invokes the installed CLI:

在工作區任務或指令中設定：

```sh
pmr classify --stdin --json < prompt.txt
```

A rule may instruct the agent to consult this local result before high-risk changes. Adapt stdin handling to the editor's task facility. This is an explicit local command integration, not a claim of automatic native hook support.

可在規則中要求高風險變更前先參考此本機結果，並依編輯器任務功能調整標準輸入。這是明確呼叫的本機指令整合，不宣稱具有原生自動 Hook 支援。
