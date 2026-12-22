# The three editions: Claude, Codex, Gemini

[Traditional Chinese](three.zh-TW.md) · [Automatic routing settings](auto.md) · [Install steps for an AI](ai-install.md)

All three do the same thing. The tool's own model judges each question, then the router sets the reasoning effort for that question (Low, Medium, High or Extra High). It reads the conversation: "continue" keeps the difficulty of the task in progress, and a retry after a failure goes one level up.

## Common to all three

- Start a message with `[low]`, `[medium]`, `[high]` or `[xhigh]` to set the effort for that question, or `[manual]` to leave it alone.
- Each question waits about 2 seconds longer and spends a little extra quota on the judging.
- Model switching is off by default. When on, the first question of a new conversation may go lighter or stronger; after that the model only goes up. If you change the model yourself, your choice stays.

## Claude

```sh
claude plugin install prompt-model-router --marketplace shanheguanjia-L/prompt-model-router
```

Then use `claude` as usual. Toggle with `/pmr on` and `/pmr off`. See the [mod guide](../mod/README.md).

## Codex

Install and sign in to the official Codex CLI, then type `pmr codex` instead of `codex`:

```sh
pmr codex                          # the official interface
pmr codex -m gpt-6-sol "First question"
pmr codex resume SESSION_ID
pmr codex exec "One question and done"
```

**How it works.** The official Codex interface can connect to a separate Codex backend with `--remote`. `pmr codex` sits between the official interface and the official backend, passes messages through, and changes only the effort and model fields of each question. The official program keeps your sign-in; the router does not read it. The connection is local and uses a new random token on every start.

**Limits**
- OpenAI marks this connection as experimental, so a Codex update may break it. If that happens, go back to `codex`.
- Codex remembers the effort and model of the last question. If you later resume the conversation with plain `codex`, it starts from those values.
- Resumed conversations get effort changes but no model changes.
- Special efforts such as Ultra are left as you set them.

## Gemini

### Google account

Install and sign in to the official Antigravity CLI (`agy`), then:

```sh
pmr gemini
pmr gemini -p "One question and done"
```

This opens a plain chat window, **not the official interface**. The official interface has no way to adjust each question: the hook documentation, read on 2026-12-22, lists no model or effort output field. The router uses ACP instead, which the Antigravity terms explicitly allow. `agy` keeps your sign-in.

- `/new` starts a conversation, `/exit` leaves, Ctrl+C stops an answer.
- When Gemini wants to edit files or run commands, your Antigravity permission settings decide whether you are asked. With `-p`, anything that needs approval is refused.
- For images, resuming old conversations and other slash commands, use the official interface.
- Every 20 questions add one judging conversation to your Antigravity list.

### API key

With `GEMINI_API_KEY` set, `pmr gemini` opens the **official interface** instead: `agy` if installed, otherwise `gemini`, with the same arguments. It uses `GOOGLE_GEMINI_BASE_URL`, which both support, to route requests through your computer before they go to Google. The key is sent only to Google, or to the URL you had already set.

- Older models that use `thinkingBudget`, such as Gemini 2.5, keep their effort.
- Switching happens only among Hydrogen, Neon and Carbon. Other models stay as they are.

## Switching models

```sh
pmr switch on      # pmr codex and pmr gemini
```

| | Low | Medium | High | Extra High |
|---|---|---|---|---|
| Claude | Sonnet | Sonnet | Opus | Opus |
| Codex | Sol | Sol | Astra | Astra |
| Gemini | Hydrogen | Neon | Neon | Neon |

These are family names; the newest listed version is used. Change them in the [settings file](auto.md#2-switch-models). For Claude, turn on the plugin option `switchModel`.

## What has been tested

On Linux, 2026-12-22:

| Edition | Setup | Result |
|---|---|---|
| Codex 0.178.0, 0.179.0 | Real sign-in, official interface and `exec` | Easy question Sol at Low, proof Astra at Extra High, matching Codex's own session log; interrupting and command approval work |
| Antigravity 1.6.2 | Real sign-in, chat window | Easy question Hydrogen at Low, debugging Neon at High, created a file |
| Antigravity 1.6.2, Gemini CLI 0.74.1 | Official interface, **fake** Gemini service | Correct model and effort sent, labels kept out of the history |
| Claude Code | Real sign-in, official interface | See the [mod guide](../mod/README.md) |

Not tested yet: a real Gemini API key, macOS and Windows.
