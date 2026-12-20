---
name: prompt-model-router
description: Use when the user asks which AI model or thinking effort level to use for a prompt, wants to evaluate prompt difficulty before executing, asks to route a task to a matching model tier or subagent, or wants to avoid wasting quota on trivial tasks or under-powering high-risk work. Triggers on "用什麼模型", "選哪個模型", "評估提示詞難度", "這題難度", "模型路由", "根據難度選模型", "派適合的模型執行", "大砲打小鳥", "which model should I use", "prompt difficulty", "model router".
---

# 提示詞模型路由 v2

使用者明確詢問選模或要求依難度分派工作時，先執行離線評估：

```bash
pmr classify --stdin --json --lang zh-TW
```

尚未安裝套件時使用 `python3 scripts/classify.py --stdin --json`。若已知模型，加上 `--current-model`；批次請逐題評估。SDK 與完整安裝方式見 [繁體中文說明](README.zh-TW.md)。

## 判定與覆核

- 先確認 `intent`。只有動作請求與高風險標的同時成立，才允許保底。
- 指令段與素材段分離。翻譯、摘要、格式轉換及概念說明不觸發保底；同一句另外要求真實修改時，仍按動作判定。
- `escalations` 列出十二種具名保底；L3 保底不可降至 L2，偶發併發問題及高風險跨系統架構不可降至 L3。
- `semantic_check_needed` 為真時，先確認實際涉及的檔案、耦合與測試，再透過 SDK `override_level` 覆核。覆核低於保底會被拒絕並留下警告。
- 模型名稱不明時採 `unknown`，不可猜測。名稱與推薦完全以 [模型註冊表](src/prompt_model_router/data/models.json) 為準；這是本機路由政策，不是廠商目前可用性的宣告。

## 互動

純選模問題只回報等級、風險理由、推薦與思考強度，不執行被評估的任務。使用者要求執行時，依其既有授權完成工作；是否分派子代理取決於環境實際能力。

Hook 只在已確認錯配或明示選模時提供資訊。未知模型、錯誤或判斷不確定時保持靜默；不轉送提示詞原文。自動 Hook 的資訊是建議，不會切換模型、執行任務或連網。

## 文件

- [v2 設計](docs/zh-TW/design.md)
- [整合設定](docs/integration/README.md)
- [變更與未通過驗收項目](CHANGELOG.md)

## 推理檔位

只要估計檔位時可用 `pmr effort --stdin --json`。依模型的真實選項傳入 `--supported`，承接前一題時加上同一對話的 `--previous`。預覽中的 `target` 和 `selected` 不能當作實際設定。使用者明確要求連接原生聊天時，參閱 [Orca 在 macOS、Windows 和 Linux 上的安裝、核對及還原](docs/integration/orca.md)。
