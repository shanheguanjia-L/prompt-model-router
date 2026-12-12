# v1 相容測試豁免

原始 `e77a98f` 的 `tests/test_classify.py` 與 `tests/test_hook.py` 已逐位元組搬至 `original/`，沒有修改內容。`test_suite.py` 只修正搬移後的目錄參考，並精確豁免下列一個測試方法；兩種 discover 指令都使用此載入器。`original/` 不設套件入口，避免自動重複收集。

| 缺陷 | 方法 | 原因 |
|---|---|---|
| V1-D02 | `TestRouterHook.test_turn1_unknown_model_still_guards_high_stakes_and_l4` | v1 對未知模型的高風險請求注入警示；v2 核心原則要求「判斷不確定時一律靜默」，因此未知模型應保持靜默。新行為由 `tests/test_hook_v2.py` 的未知模型測試驗證。 |

未對應缺陷編號的豁免數：0。
