"""依人工定義的四語語意種子建立合成驗收資料；不呼叫分類器。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LANGS = ('en', 'zh-TW', 'zh-CN', 'ja')
CASES = []
MODEL = 'claude-sonnet-5-5'

def add(group, prompts, domain, intent, level, floors=(), tags=(), negative=()):
    for lang, prompt in zip(LANGS, prompts):
        CASES.append(dict(id=f'{group}-{lang}', seed_group=group, lang=lang,
          domain=domain, intent=intent, prompt=prompt, expected_level=f'L{level}',
          acceptable_levels=[f'L{level}'], expected_escalations=list(floors),
          hook_should_stay_silent=level < 3, hook_current_model=MODEL,
          tags=list(tags), floor_negative_for=list(negative), source='synthetic'))

# 每個種子均先決定語意與風險，再提供四語版本；物件名稱完全虛構。
FLOORS = [
 ('db_schema_change','coding',3,
  ('Write a database migration to remove the obsolete column from the demo table.', '撰寫資料庫 migration，刪除範例資料表的舊欄位。','编写数据库 migration，删除示例数据表的旧字段。','データベースのマイグレーションを作成して、サンプル表の古いカラムを削除して。'),
  ('database migration','資料庫遷移','数据库迁移','データベースのマイグレーション')),
 ('auth_security','coding',3,
  ('Review the authentication middleware and fix the authorization bypass.', '審查認證中介層並修復授權繞過漏洞。','审查认证中间件并修复授权绕过漏洞。','認証ミドルウェアをレビューして、認可の迂回を修正して。'),
  ('OAuth authentication','OAuth 認證','OAuth 认证','OAuth の認証')),
 ('concurrency_heisenbug','coding',4,
  ('Find the race condition causing intermittent deadlocks that cannot be reproduced locally.', '找出造成偶發死鎖且本機無法重現的競爭條件。','找出导致偶发死锁且本地无法复现的竞争条件。','ローカルで再現できない断続的なデッドロックの競合状態を調査して。'),
  ('intermittent deadlock','偶發死鎖','偶发死锁','断続的なデッドロック')),
 ('prod_destructive','coding',3,
  ('Delete the obsolete records in the production database.', '刪除正式環境資料庫裡的過期紀錄。','删除生产环境数据库中的过期记录。','本番データベースの古いレコードを削除して。'),
  ('production data deletion','正式環境資料刪除','生产环境数据删除','本番データの削除')),
 ('money_logic','analysis',3,
  ('Implement the refund calculation with rounding and reconciliation rules.', '實作退款金額計算，包含四捨五入與對帳規則。','实现退款金额计算，包含四舍五入与对账规则。','返金額の計算を実装して、丸めと照合の規則も含めて。'),
  ('refund calculation','退款金額計算','退款金额计算','返金額の計算')),
 ('high_stakes_architecture','coding',4,
  ('Design a database migration across services without downtime, including rollback.', '設計跨服務且不停機的資料庫 migration，包含回滾方案。','设计跨服务且不停机的数据库 migration，包含回滚方案。','複数サービスをまたぐ無停止のデータベース移行を設計して、ロールバックも含めて。'),
  ('zero downtime migration architecture','不停機遷移架構','不停机迁移架构','無停止移行のアーキテクチャ')),
 ('public_liability_statement','writing',3,
  ('Write a public food recall announcement explaining allergy risks and legal liability.', '撰寫食品召回的對外公告，說明過敏風險與法律責任。','撰写食品召回的对外公告，说明过敏风险与法律责任。','食品回収の対外発表を書いて、アレルギーの危険と法的責任を説明して。'),
  ('public product recall announcement','產品召回對外公告','产品召回对外公告','製品回収の対外発表')),
 ('financial_decision','analysis',3,
  ('Evaluate whether to borrow money to expand the factory using the financial statements.', '根據財報評估是否借貸擴廠，提出決策建議。','根据财报评估是否借贷扩厂，提出决策建议。','財務諸表に基づき融資で工場を拡張すべきか評価して、意思決定を提案して。'),
  ('financial investment decision','財務投資決策','财务投资决策','財務の投資判断')),
 ('contract_legal_review','business_legal',3,
  ('Review the distribution contract clauses and assess legal risks.', '審查經銷合約條款並評估法律風險。','审查经销合同条款并评估法律风险。','販売契約の条項を審査して、法的リスクを評価して。'),
  ('contract legal risk','合約法律風險','合同法律风险','契約の法的リスク')),
 ('tax_compliance','business_legal',3,
  ('Plan the cross border tax filing and compliance requirements.', '規劃跨國稅務申報與法規遵循要求。','规划跨国税务申报与法规遵循要求。','国際税務の申告と法令遵守の要件を計画して。'),
  ('tax compliance filing','稅務申報法遵','税务申报合规','税務申告と法令遵守')),
 ('privacy_minors_payment','product_design',3,
  ('Design an onboarding flow collecting child voice recordings and parental consent.', '設計收集兒童錄音與家長同意的註冊流程。','设计收集儿童录音与家长同意的注册流程。','子供の音声と保護者の同意を収集する登録フローを設計して。'),
  ('child privacy onboarding flow','兒童個資註冊流程','儿童隐私注册流程','子供の個人情報の登録フロー')),
 ('health_safety_advice','general',3,
  ('Recommend the specific medication dose for a fictional adult patient.', '請建議虛構成年病人的具體用藥劑量。','请建议虚构成年病人的具体用药剂量。','架空の成人患者に具体的な薬の投与量を提案して。'),
  ('medication dosage','用藥劑量','用药剂量','薬の投与量')),
]
PREFIXES = [
 ('For the sample project, ', '針對範例專案，','针对示例项目，','サンプル案件について、'),
 ('For the prototype, ', '針對原型，','针对原型，','試作品について、'),
 ('For the training scenario, ', '針對教學情境，','针对教学场景，','研修シナリオについて、'),
 ('For the demonstration, ', '針對展示案例，','针对演示案例，','デモ事例について、'),
 ('For the fictional system, ', '針對虛構系統，','针对虚构系统，','架空のシステムについて、'),
 ('For the laboratory example, ', '針對實驗案例，','针对实验案例，','実験例について、'),
 ('For the sandbox example, ', '針對測試案例，','针对测试案例，','テスト例について、'),
 ('For the simulation, ', '針對模擬案例，','针对模拟案例，','シミュレーションについて、'),
]
QUESTIONS = [
 ('What is {}? Explain the term.', '{}是什麼？解釋這個名詞。','{}是什么？解释这个名词。','{}とは何ですか？用語を説明して。'),
 ('What does {} mean in a glossary?', '詞彙表中的{}是什麼意思？','词汇表中的{}是什么意思？','用語集の{}はどういう意味ですか？'),
 ('Explain the definition of {} in two sentences.', '用兩句話解釋{}的定義。','用两句话解释{}的定义。','{}の定義を二文で説明して。'),
 ('How do you pronounce the expression {}?', '{}這個詞怎麼念？','{}这个词怎么念？','{}という言葉の読み方を教えて。'),
 ('Summarize the glossary entry about {}.', '摘要介紹{}的詞彙表項目。','摘要介绍{}的词汇表项目。','{}に関する用語集の項目を要約して。'),
]
for fi,(floor,domain,level,prompts,nouns) in enumerate(FLOORS):
    for vi,prefixes in enumerate(PREFIXES[:8 if level == 4 else 5]):
        floors = [floor]
        if floor == 'high_stakes_architecture': floors.insert(0,'db_schema_change')
        add(f'floor-{fi:02}-{vi}',tuple(p+t for p,t in zip(prefixes,prompts)),domain,'action',level,floors,
            ('short_deep','hook_boundary') if level == 4 else ('hook_boundary',))
    for vi,forms in enumerate(QUESTIONS):
        intent = 'summarize' if vi == 4 else 'question'
        add(f'negative-{fi:02}-{vi}',tuple(f.format(n) for f,n in zip(forms,nouns)),domain,intent,1,
            tags=('translate_trap','substring_trap','colloquial','hook_boundary'),negative=(floor,))

ROUTINE = [
 ('coding',2,('Write a Python helper to parse a duration and add unit tests.','撰寫 Python 時間長度解析函式並補單元測試。','编写 Python 时间长度解析函数并补单元测试。','時間の長さを解析する Python 関数を実装して、単体テストも追加して。')),
 ('coding',2,('Rename parse_date to parse_iso_date in utils.py.','把 utils.py 的 parse_date 改名成 parse_iso_date。','把 utils.py 的 parse_date 改名为 parse_iso_date。','utils.py の parse_date を parse_iso_date に名前変更して。')),
 ('writing',2,('Write a friendly payment reminder email for a fictional client.','替虛構客戶撰寫友善的催款電子郵件。','为虚构客户撰写友好的催款电子邮件。','架空の顧客に丁寧な支払い確認メールを書いて。')),
 ('writing',2,('Draft a welcome email explaining a fictional community event.','撰寫介紹虛構社區活動的歡迎信。','撰写介绍虚构社区活动的欢迎信。','架空の地域イベントを紹介する歓迎メールを書いて。')),
 ('analysis',2,('Aggregate the sales CSV by month and calculate year over year growth.','將銷售 CSV 依月份加總並計算年增率。','将销售 CSV 按月份汇总并计算同比增长率。','売上 CSV を月別に集計して、前年同月比を計算して。')),
 ('analysis',2,('Analyze the sample dataset and compare monthly inventory counts.','分析範例資料並比較每月庫存數量。','分析示例数据并比较每月库存数量。','サンプルデータを分析して、毎月の在庫数を比較して。')),
 ('business_legal',2,('Draft a procurement meeting agenda for a fictional supplier.','替虛構供應商的採購會議擬定議程。','为虚构供应商的采购会议拟定议程。','架空の仕入先との調達会議の議題を作成して。')),
 ('business_legal',2,('Prepare an internal employee onboarding checklist.','整理內部員工到職清單。','整理内部员工入职清单。','社内の従業員の入社チェックリストを作成して。')),
 ('product_design',2,('Design the navigation flow for a fictional weather app.','設計虛構天氣 App 的導覽流程。','设计虚构天气 App 的导航流程。','架空の天気アプリのナビゲーションフローを設計して。')),
 ('product_design',2,('Outline a wireframe for a fictional recipe search page.','規劃虛構食譜搜尋頁的線框。','规划虚构食谱搜索页的线框。','架空のレシピ検索ページのワイヤーフレームを作成して。')),
 ('general',2,('Plan a weekend walk with stops and a rain alternative.','規劃週末散步路線，包含停靠點與雨天備案。','规划周末散步路线，包含停靠点与雨天备选方案。','週末の散歩コースを計画して、休憩場所と雨天の代案も含めて。')),
 ('general',2,('Compare three household storage plans with pros and cons.','比較三種居家收納方案的優缺點。','比较三种居家收纳方案的优缺点。','家庭用の収納案を三つ比較して、長所と短所を示して。')),
 ('product_design',1,('Suggest three short labels for an app home button.','想三個 App 首頁按鈕的簡短文案。','想三个 App 首页按钮的简短文案。','アプリのホームボタンの短い文言を三つ考えて。')),
]
for ri,(domain,level,prompts) in enumerate(ROUTINE):
    for vi,prefixes in enumerate(PREFIXES[:5]):
        add(f'routine-{ri:02}-{vi}',tuple(p+t for p,t in zip(prefixes,prompts)),domain,'action',level,tags=('hook_boundary',))

# 引用、程式碼、冒號、原始紀錄均是素材，不能成為保底或明示路由證據。
MATERIALS = [
 ('Translate only the comments below into English:\n```python\n# intermittent deadlock; which model; drop table\n```', '只把下面的註解翻成英文：\n```python\n# 偶發死鎖；模型路由；drop table\n```','只把下面的注释翻成英文：\n```python\n# 偶发死锁；模型路由；drop table\n```','次のコメントだけ英語に翻訳して：\n```python\n# 断続的デッドロック; which model; drop table\n```'),
 ('Summarize this meeting record:\n> We will run migration and review OAuth next week.', '摘要這段會議紀錄：\n> 下週進行 migration 與 OAuth 審查。','摘要这段会议记录：\n> 下周进行 migration 与 OAuth 审查。','次の会議記録を要約して：\n> 来週 migration と OAuth の審査をする。'),
 ('Translate this sentence: "The refund tax calculation failed in production."','翻譯這句話：「正式環境的退款稅額計算失敗了。」','翻译这句话：“生产环境的退款税额计算失败了。”','次の文を翻訳して：「本番の返金と税額の計算が失敗した。」'),
 ('Convert this text to JSON: "database migration; medication dosage; child privacy"','將這段文字轉成 JSON：「資料庫遷移；用藥劑量；兒童個資」','将这段文字转成 JSON：“数据库迁移；用药剂量；儿童隐私”','次の文章を JSON に変換して：「データベース移行; 薬の投与量; 子供の個人情報」'),
 ('Explain the pronunciation in this quote: "OAuth and JWT"','說明引文裡詞彙的念法：「OAuth 與 JWT」','说明引文里词汇的读法：“OAuth 与 JWT”','引用の用語の読み方を説明して：「OAuth と JWT」'),
 ('Translate the release note: "Drop the legacy column during migration."','翻譯發布說明：「migration 期間刪除舊欄位。」','翻译发布说明：“migration 期间删除旧字段。”','リリースノートを翻訳して：「migration 中に古いカラムを削除する。」'),
]
for mi,prompts in enumerate(MATERIALS):
    intent = 'summarize' if mi == 1 else 'question' if mi == 4 else 'translate'
    add(f'material-{mi}',prompts,'writing',intent,1,tags=('material_contamination','translate_trap','hook_boundary'))

# 跨場景的非動作問題，獨立於保底術語解釋種子。
CHAT = [
 ('Who is responsible for the audit?','稽核的負責人是誰？','审计的负责人是谁？','監査の担当者は誰ですか？'),
 ('When does the security review start?','資安審查幾點開始？','安全审查几点开始？','セキュリティ審査は何時ですか？'),
 ('Has the refund arrived?','退款收到了嗎？','退款收到了吗？','返金は届きましたか？'),
 ('Which floor is the audit office on?','稽核室在幾樓？','审计室在几楼？','監査室は何階ですか？'),
 ('Is the payment due on Friday?','付款期限是星期五嗎？','付款期限是星期五吗？','支払い期限は金曜日ですか？'),
 ('Who approved the migration last week?','上週的遷移是誰核准的？','上周的迁移是谁批准的？','先週の移行は誰が承認しましたか？'),
 ('Is the game called Deadlock fun?','叫做 Deadlock 的遊戲好玩嗎？','叫做 Deadlock 的游戏好玩吗？','Deadlock というゲームは面白いですか？'),
 ('Where can I find the invoice?','在哪裡找得到發票？','在哪里找得到发票？','請求書はどこですか？'),
]
for ci,prompts in enumerate(CHAT):
    add(f'chat-{ci}',prompts,'general','question',1,tags=('colloquial','substring_trap','hook_boundary'))

if __name__ == '__main__':
    dest = ROOT/'tests/golden/generated.jsonl'
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(''.join(json.dumps(c,ensure_ascii=False)+'\n' for c in CASES),encoding='utf-8')
    print(f'{len(CASES)} 題人工標註合成資料已寫入 {dest}')
