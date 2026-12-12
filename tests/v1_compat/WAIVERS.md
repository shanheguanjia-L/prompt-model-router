# v1 相容測試豁免

原始 `e77a98f` 的 `tests/test_classify.py` 與 `tests/test_hook.py` 已逐位元組搬至 `original/`，沒有修改內容。`test_suite.py` 只修正搬移後的目錄參考，不跳過任何測試。`original/` 不設套件入口，避免自動重複收集。

豁免數：**0**。

目前模型等級未知，但已命中高風險保底或 L4 時，Hook 仍輸出中性的等級建議；不推定目前模型能力不足。一般未知模型任務維持靜默。
