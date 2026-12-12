# Design and trust boundaries

The package accepts text and optional model, language, domain, registry, vendor, and level-override settings. It produces a dataclass with a stable JSON representation. It does not execute the requested task or contact model providers.

## Instruction and material separation

剖析器只隔離完整且同字元關閉的圍欄、區塊引用與明確素材標頭後的文字；指示內引號與 Markdown 標題保留，未關圍欄整段退回指示。 Classification uses instructions for intent and task type. Material contributes scope and density. 指示要求編輯、執行、套用素材或依素材撰寫對外聲明時，素材可提供風險證據；執行素材時亦檢查其中的破壞性操作。純寫信排除不會停用混合請求中的獨立高風險操作。

The action gate runs before risk floors. Questions, translations, summaries, formatting conversions, and conversation cannot activate a risk floor. Ordinary implementation and high-stakes actions remain distinct. Floor rejections are observable through warning codes.

## Registry matching

A model identifier is NFKC normalized, lowercased, and split at separators. Rules match complete tokens. 完全一致優先，再比較相鄰 token 規則長度；不跳過數字或任意文字。版本位置不同須由 match.token_alternatives 明列。同優先級卻有不同等級時回傳未知；同等級按 id 穩定決勝。 Local size fallback grants no tier above L3.

The registry is a routing policy. Its review date is not a provider availability claim. Source URLs document reference origins; an offline build cannot verify live URLs or performance. Custom deployments should use explicit registry overrides for their verified model identifiers.

## Output and localization

JSON keys remain English. Human-readable classifications, advice, and labels come from locale catalogs. The compatibility script selects Traditional Chinese unless explicitly overridden. SDK and CLI share one evaluation function.

## Hook safety

Hook imports and payload parsing are enclosed in a fail-open boundary. Output preserves the supported platform envelope. Cards use policy labels and recommendations and do not include source prompt text. Persistent state contains hashes rather than prompt content; permissions are 0700 for directories and 0600 for files. Deduplication should identify a turn rather than suppressing a new user message indefinitely.

## Verification boundaries

The repository includes synthetic golden cases, regression evidence captured from v1, adversarial cases, import and data-driven-name audits, malformed payload tests, and evaluation thresholds. Acceptance requires an independent holdout, an executed cross-platform matrix, and remote gate evidence. Configuring these checks does not establish their success.

## 稽核修正與計算方式

維度與分數是等級衍生的展示值，並非獨立評分；domain_confidence 是依實際命中文字計算的支持度，不是校準機率。完整表格、公式、人工指定值與限制見[繁體中文設計正本](../zh-TW/design.md#分數維度與領域支持度)。

Hook 預設 auto 語言，未知模型遇保底或 L4 仍提供中性提醒。個人 statusline 檔須明確設定 PMR_STATUSLINE_FILE；關閉檔為 ~/.config/prompt-model-router/off，無輪次識別時以固定十分鐘時間窗去重。evaluation.py 供安裝後 pmr eval 使用並延遲載入，分類與 Hook 不載入題庫。
