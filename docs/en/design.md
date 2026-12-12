# Design and trust boundaries

The package accepts text and optional model, language, domain, registry, vendor, and level-override settings. It produces a dataclass with a stable JSON representation. It does not execute the requested task or contact model providers.

## Instruction and material separation

The parser identifies fenced code, block quotations, quoted material, and source text following transformation instructions. Classification uses instructions for intent and task type. Material contributes scope and density. Risk signals in material are considered only when instructions explicitly request a risky change to that material.

The action gate runs before risk floors. Questions, translations, summaries, formatting conversions, and conversation cannot activate a risk floor. Ordinary implementation and high-stakes actions remain distinct. Floor rejections are observable through warning codes.

## Registry matching

A model identifier is NFKC normalized, lowercased, and split at separators. Rules match complete tokens. Numeric version tokens may occur between a model family and a mode suffix. Arbitrary text cannot be inserted between rule tokens. Longer rules win before generic family rules. Local size fallback grants no tier above L3.

The registry is a routing policy. Its review date is not a provider availability claim. Source URLs document reference origins; an offline build cannot verify live URLs or performance. Custom deployments should use explicit registry overrides for their verified model identifiers.

## Output and localization

JSON keys remain English. Human-readable classifications, advice, and labels come from locale catalogs. The compatibility script selects Traditional Chinese unless explicitly overridden. SDK and CLI share one evaluation function.

## Hook safety

Hook imports and payload parsing are enclosed in a fail-open boundary. Output preserves the supported platform envelope. Cards use policy labels and recommendations and do not include source prompt text. Persistent state contains hashes rather than prompt content; permissions are 0700 for directories and 0600 for files. Deduplication should identify a turn rather than suppressing a new user message indefinitely.

## Verification boundaries

The repository includes synthetic golden cases, regression evidence captured from v1, adversarial cases, import and data-driven-name audits, malformed payload tests, and evaluation thresholds. Acceptance requires an independent holdout, an executed cross-platform matrix, and remote gate evidence. Configuring these checks does not establish their success.
