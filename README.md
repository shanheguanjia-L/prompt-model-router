# prompt-model-router

An offline, zero-dependency Python tool that routes prompts to four capability tiers. It separates instructions from supplied material, applies risk floors only to action requests, and stays quiet when the current model fits the task.

[Traditional Chinese guide](README.zh-TW.md) · [Orca](docs/integration/orca.md) · [Design](docs/en/design.md) · [Integration](docs/integration/README.md) · [Changelog](CHANGELOG.md)

## Three editions: Claude, Codex, Gemini

The router judges how hard each question is and sets the reasoning effort for that question. With one switch it also changes the model. The judging is done by the tool's own model through your existing sign-in, and each answer starts with the effort actually used.

| Edition | How | Interface |
|---|---|---|
| Claude | `claude plugin install prompt-model-router --marketplace shanheguanjia-L/prompt-model-router`, then use `claude` as usual | Official Claude Code |
| Codex | Type `pmr codex` instead of `codex`, same arguments | Official Codex |
| Gemini (Google account) | `pmr gemini` | A plain chat window over the official ACP interface |
| Gemini (API key) | Set `GEMINI_API_KEY`, run `pmr gemini` | Official Antigravity CLI or Gemini CLI |

Model switching is off by default. Turn it on in the plugin settings for Claude, or with `pmr switch on` for Codex and Gemini. See [the three editions](docs/three.md) for details and limits.

## Not technical? Let your AI install it

Paste this to an AI that can operate your computer, such as Claude Code, Codex or Antigravity:

> Read https://github.com/shanheguanjia-L/prompt-model-router/blob/main/docs/ai-install.md and set it up for me, then tell me the result in plain words.

## `pmr effort` · [Orca · macOS · Windows · Linux](docs/integration/orca.md)

```sh
pmr effort "Debug an intermittent deadlock" --supported low,medium,high --json
# target = xhigh, selected = high, limited = true
```

## Automatic routing (optional)

In Orca chats the router can read conversation context, ask a classifier of your choice and switch models. Bring a Claude Code sign-in, an API key, any OpenAI compatible server or your own program. Other tools can call `pmr route`. Both the classifier and model switching are off by default. See [automatic routing](docs/auto.md).

## Requirements

Python 3.10 or newer. Core routing, packaging, unit tests, and evaluation use only the standard library. No API keys, model downloads, or network services are required.

## Installation

Build the wheel and standalone zipapp locally:

```sh
python3 build_backend.py
python3 -m venv /tmp/pmr
/tmp/pmr/bin/python -m pip install --no-index dist/prompt_model_router-2.2.0-py3-none-any.whl
/tmp/pmr/bin/pmr --version
python3 dist/pmr.pyz --version
```

The project also supports `pip install .` with its standard-library PEP 517 build backend, and `pipx install` from the generated wheel when pipx is already available.

## Command line

```sh
pmr classify "Rename a helper function and update its tests" --json
pmr classify "Translate the attached release notes" --lang en
pmr classify --stdin --json < prompt.txt
pmr models list --json
pmr models resolve "gemini-2.5-pro" --explain
pmr hook --test "Write a migration to remove an obsolete column" --model claude-sonnet
pmr eval --golden tests/golden --report out/eval.json --stats
```

`python -m prompt_model_router` provides the same commands. Invalid arguments exit with status 2. JSON results include `schema_version: "2.0"` and `router_version`; [the schema](schema/result.v2.json) defines the stable structure.

## Python SDK

```python
from prompt_model_router import evaluate, resolve_model, __version__

result = evaluate("Rename a helper function and update its tests", lang="en")
print(result.level)
print(result.to_dict())
print(resolve_model("my-local-model:32b"))
```

`evaluate(prompt, *, current_model=None, lang="auto", domain="auto", registry=None, override_level=None, vendors=None)` returns a dataclass. Its dictionary matches CLI JSON for the same options. A manual override cannot lower a risk floor; rejection appears in `warnings`.

## Classification policy

L1 covers mechanical transformations and concepts. L2 covers routine implementation and writing. L3 covers difficult reasoning and actions with high stakes. L4 covers intermittent concurrency failures and risky changes spanning systems, tenants, or uninterrupted operation.

The six domains are `coding`, `writing`, `analysis`, `business_legal`, `product_design`, and `general`. Supported interface languages are English, Traditional Chinese, Simplified Chinese, and Japanese. Automatic language selection follows the instruction segment; undetermined input falls back to English.

Definitions, translation, summarization, and formatting do not activate risk floors. Source code, quotations, and reference blocks cannot turn a documentation task into a high-risk implementation request. Material can contribute risk only when the instruction explicitly requests a risky action on that material.

分數與維度屬於最終等級衍生的展示值，領域信心值是詞彙支持度。精確公式與限制見[設計說明](docs/zh-TW/design.md#分數維度與領域支持度)。

## Model registry

The packaged [registry](src/prompt_model_router/data/models.json) covers eleven vendors, including local models, and offers at least six vendor choices per tier. Model names are normalized with NFKC and resolved by token rules, with exact names taking priority, followed by contiguous token rule length. Numeric version tokens are never skipped, and equally specific rules declaring different tiers return unknown. Unknown names return a null tier and `unknown` status.

Override priority is `--registry` > `PMR_REGISTRY` > `~/.config/prompt-model-router/models.json` > built-in data. Selected overrides merge by `id`; `{"id": "...", "disabled": true}` removes an entry. Invalid files emit one warning and fall back to built-in data. `--vendors anthropic,ollama` filters recommendations.

Unregistered local `family:size` names use parameter counts: below 10b is L1, 10–40b is L2, and above 40b is L3. Only an explicit registry rule can grant L4. No local model server is contacted.

Registry entries are routing policies, not live benchmarks or guarantees that a provider accepts a profile name as an API model ID. `verified_at` records the local policy review date. Official source URLs are reference links and were not checked over the network during this implementation. Mode suffixes such as thinking, max, and boost can identify routing profiles.

## Hooks and compatibility

Claude Code `UserPromptSubmit` and Antigravity `PreInvocation` retain their existing JSON envelopes. Hooks emit a card for a known mismatch or explicit model-routing request.

模型未知但任務已命中高風險保底或 L4 時，Hook 仍提供中性等級提醒。一般未知模型任務與損壞輸入安靜放行。Hook 預設語言為 `auto`；個人 statusline 檔只有明確設定 `PMR_STATUSLINE_FILE` 時才讀取。無輪次識別時，僅在固定十分鐘時間窗內去重。 Prompt text is never copied into the card, and local state stores only hashes with restrictive permissions and a 100-entry limit.

```sh
python3 scripts/classify.py --json --current-model claude-sonnet "Rename a helper function"
python3 scripts/hook.py --test "Translate the attached notes" --model claude-sonnet
```

The compatibility classifier defaults to Traditional Chinese. The existing `--stdin`, `--json`, `--current-model`, `--test`, `--model`, and `--platform` options remain available. Creating `~/.config/prompt-model-router/off` silences hooks. See [integration examples](docs/integration/README.md) for five agent environments.

## Verification

```sh
python3 -m unittest discover -s tests -v
pmr eval --golden tests/golden --report out/eval.json \
  --fail-under exact=0.85,within1=0.98,floor_recall=1.0,colloquial_fp=0,hook_silence=1.0
```

Fixtures use synthetic data. Evaluation reports include per-language and domain accuracy, floor recall, severe errors, colloquial false positives, and hook boundaries. A separate acceptance-party holdout is required before release. The CI matrix declares Python 3.10–3.13 across Linux, macOS, and Windows; local results do not establish that all twelve CI jobs passed. No remote PR or CI execution is implied by a local test run.

## Limitations

This deterministic router uses explicit linguistic rules. It cannot verify a claim inside a prompt or inspect a referenced workspace automatically. Review ambiguous tasks in context, and retain all detected risk floors. See [known release limitations](CHANGELOG.md) and the local acceptance report for unverified external checks.

## License

MIT. See [LICENSE](LICENSE).
