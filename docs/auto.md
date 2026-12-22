# Automatic routing: context, pluggable classifier, model switching

[繁體中文](auto.zh-TW.md) · [Orca setup](integration/orca.md)

Everything here is optional. Without a config file nothing leaves your machine and your model is never changed.

## Quick start

```sh
pmr config --init                 # writes ~/.config/prompt-model-router/auto.json
python3 scripts/orca/setup.py install --agent all --workspace /path/to/project
```

`--agent all` installs every agent it can find and reports the ones it cannot. `PMR_CONFIG` overrides the config path. Workspace files are never read as configuration, so a cloned repository cannot redirect your prompts. Open a new chat after editing the config.

## Claude Code mod (no Orca needed)

For Claude Code alone, install the [mod](../mod/README.md). It does per-prompt effort and model routing in the terminal, does not read `auto.json`, and is toggled with `/pmr`.

Codex and Antigravity are routed automatically only inside Orca chat. For their own terminal UIs, the official hook docs read on 2026-12-22 list no output field that changes the model or effort of the current prompt; point the tool at the local gateway below instead.

## Local gateway (`pmr serve`)

For tools without Mods. Point the tool's API base URL at this machine and set the model to `auto`; each prompt gets a model and an effort level. Chat completions, responses and messages formats are supported without conversion, so the upstream must accept what your tool sends.

```json
{"serve": {"upstream": "https://api.openai.com/v1",
           "levels": {"low": "small-model", "medium": "small-model", "high": "big-model", "xhigh": "big-model"}}}
```

A level can also be an object, `{"model": ..., "upstream": ..., "api_key_env": ...}`, to use a different service. The tool's own key and cookies go only to the top-level `upstream`; other services get the key named by `api_key_env`, or none. No format conversion is done here: to reach providers with their own API shape, put [LiteLLM](https://docs.litellm.ai/) behind the gateway (tried with 1.114.2 against mock Gemini and Ollama endpoints; check its security advisories and pin a version).

Run `pmr serve` and use `http://127.0.0.1:8790/v1` with model `auto`. `levels` is required and ordered weak to strong. Without `api_key_env` the tool's own key is passed through; with it, any local program can spend that key through this port. Other model names pass through untouched. The model only moves up within a conversation. It listens on loopback only and does not store prompts. Use API keys, not subscription credentials.

Tested with Codex CLI 0.178.0, Claude Code 2.1.355 and CodeBuddy Code 2.191.3 against a mock upstream only. No real provider, and no WorkBuddy desktop, has been tested.

## 1. Choose a classifier

Set `classifier` in the config. Model names are yours to choose.

| `type` | What it uses | Required | Optional |
|---|---|---|---|
| `rules` (default) | Offline keyword rules | nothing | |
| `claude-cli` | Your signed-in Claude Code | `model` | `executable`, `timeout` |
| `anthropic` | Anthropic API key | `model` | `api_key_env`, `effort`, `url`, `timeout` |
| `openai` | Any OpenAI compatible server, including local ones | `model` | `url`, `api_key_env`, `timeout` |
| `command` | Your own program | `command` (argument list) | `timeout` |

```json
{"classifier": {"type": "claude-cli", "model": "sonnet"}}
{"classifier": {"type": "anthropic", "model": "claude-sonnet-5-6"}}
{"classifier": {"type": "openai", "model": "YOUR_LOCAL_MODEL", "url": "http://localhost:11434/v1/chat/completions"}}
{"classifier": {"type": "command", "command": ["python3", "/path/to/my_classifier.py"]}}
```

After editing, run `pmr config --test`. It calls the classifier once and fails loudly if it cannot answer, because chats fall back silently.

A `command` program reads `{"system": ..., "input": ...}` on standard input and prints one digit from 1 to 4. Any error, timeout (8 seconds by default), refusal or other output falls back to the offline rules. Set `"effort": null` for Anthropic models that reject the effort field.

**Privacy and cost.** With any type other than `rules`, the current prompt (up to 6,000 characters), up to three earlier prompts and the end of the last reply are sent to that service. This also applies when the chat itself runs on another vendor. Calls use your own quota or billing and delay each message by the call time. Nothing is written to disk.

**Terms.** `claude-cli` runs the unmodified Claude Code binary with your own sign-in. Anthropic's [legal page](https://code.claude.com/docs/en/legal-and-compliance) tells developers to use API keys and does not say whether a local tool like this may call the CLI. Read it and use `anthropic` if in doubt. Never share your sign-in through this tool.

## 2. Switch models

```json
{"switching": true}
```

The first message of a new chat may move to a lighter or stronger model. Later messages only move up. Resumed chats are never changed. Changing the model yourself, or a `[manual]` message, stops switching for that chat. A level prefix such as `[high]` sets the effort without switching.

`ladder` lists model families from weakest to strongest and `levels` picks one per difficulty. The newest listed version of a family is used, so new releases need no edit. Exact model IDs also work. A model that is not on the ladder is left alone. See [the defaults](../src/prompt_model_router/data/auto.json).

```json
{"switching": true, "models": {"claude": {"levels": {"low": "haiku", "medium": "sonnet", "high": "opus", "xhigh": "fable"}}}}
```

## 3. Connect your own tool

`pmr route` takes one JSON object on standard input. Pass the returned `state` back on the next message. The state holds up to three recent prompts; storing it is your decision.

```sh
echo '{"prompt": "Debug an intermittent deadlock", "agent": "claude", "current_model": "claude-opus-5-6",
       "available_models": ["claude-sonnet-5-6", "claude-opus-5-6"]}' | pmr route
```

The reply contains `level`, `effort`, `model`, `reason`, `manual` and `state`. Optional request fields are `supported` (effort levels your host accepts) and `reply` (the end of the last answer). `agent` picks a table under `models`, and you may add your own name there. In Python, call `prompt_model_router.route.route(request, settings)`.

## 4. Test your classifier

```sh
pmr exam examples/exam-80.json
pmr exam my-cases.json            # [{"prompt": "...", "level": "low", "history": [], "reply": ""}]
```

Use your own questions before trusting a model. Measured on 2026-12-22 with `claude-cli` and Claude Sonnet 5.6, one run each:

| Set | Offline rules | Sonnet classifier |
|---|---|---|
| `exam-80.json`, exact / within one level | 31 / 51 of 80 | 74 / 80 of 80 |
| 60 English cases sampled from the golden set | 60 / 60 of 60 | 55 / 60 of 60 |

The 80 questions and their answers were written by a model, not collected from users. The golden set was written for the offline rules, so it favours them. Neither table says anything about answer quality or money saved.

## Labels and limits

Replies start with the effort and, when switching is on, the model. Set `"language": "en"` for English labels; `pmr config --init` picks it from your locale. Live model checks were run on Linux only. With `claude-cli` on a Windows npm install, set `executable` to `["node", "<path to cli.js>"]`. Gemini through Antigravity needs a selectable model with effort levels. Updates to Orca or an agent can break an adapter.
