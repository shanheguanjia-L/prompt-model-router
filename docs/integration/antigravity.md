# Antigravity

Configure a local `PreInvocation` command using the environment's hook command settings:

在環境的 Hook 指令設定中，將 `PreInvocation` 指向：

```sh
python3 /path/to/prompt-model-router/scripts/hook.py --platform antigravity
```

Pass JSON containing `hookEventName`, `lastUserInput`, `modelName`, `conversationId`, and the platform's turn/invocation identifiers. A card uses `injectSteps`; silence is `{}`. A new user turn must have a new turn identifier so repeated text is not accidentally suppressed.

傳入含 `hookEventName`、`lastUserInput`、`modelName`、`conversationId` 與平台輪次識別資訊的 JSON。評估卡使用 `injectSteps`；靜默時為 `{}`。新一輪使用者訊息需有新的輪次識別，避免相同文字遭誤去重。
