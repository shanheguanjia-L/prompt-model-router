"""彙整實測證據與尚未成立的發布條件，不把設定檔當成執行結果。"""
import hashlib
import html
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'out'
def read(name):return json.loads((OUT/name).read_text(encoding='utf-8'))
evaluation=read('eval.json');audit=read('audit.json');package=read('package-install.json');fuzz=read('hook_checks.json')
proofs={
'A':[
'乾淨 wheel 安裝額外相依 0；AST 外部 import 0。',
'測試與 Python 子行程使用 socket 禁網閘門；未發生網路例外。',
'已安裝 CLI、模組及 zipapp 入口；錯誤參數 exit 2。',
'已安裝 SDK 與 pmr 逐題 JSON 比對，另測 source 模組入口。',
'雙語 README、設計與整合文件；H2 數一致、本機連結有效。',
'原始 v1 測試逐位元組保留；21 通過，1 項 V1-D02 豁免；所有舊鍵保留。',
'8 組錄製 fixture；兩平台注入結構 4/4、原匹配靜默 4/4。',
'相容 CLI 預設繁體中文；繁簡專用字與輸出掃描。',
'已設定 12 格 CI；本次未 push，沒有遠端矩陣執行結果。',
'全部分類輸出含 schema_version=2.0 與正確 router_version。'],
'B':[
'48 筆註冊項目、11 家廠商，各級 11 家；含本機模型。',
'src Python 模型字面字串 lint 命中 0。',
'48 筆模型 schema 驗證、id 與 token 規則衝突檢查。',
'50 個名稱邊界與未知名稱測試；NFKC、完整 token、長規則優先。',
'四層優先序、新增、改級、停用與壞結構 fallback 測試。',
'各級多廠商推薦、廠商篩選及舊三鍵保留。',
'本機參數量邊界、明確覆寫 L4；不呼叫伺服器。',
'880 題 × 5 模型，4400 筆適配判斷錯誤 0。'],
'C':[
'場景正確率及各場景分別門檻見 eval.json。',
'12 種保底各至少 5 正例、5 反例；配額不足 0。',
'全部保底正例召回及最低等級驗證。',
'全部非動作與保底反例誤觸發 0。',
'每個正例嘗試 override_level=1，均拒絕降至保底以下。',
'intent 可觀察；非 action 題目保底 0。'],
'D':[
'四語語言正確率見 eval.json，另測英文指令夾中文檔名。',
'繁簡字形、全形關鍵字與五種簡中死鎖變體測試。',
'205 組四語語意種子；保底組等級一致率 100%。',
'四語各超過 10 題純轉換與概念題，保底 0。',
'四語語系鍵完整；CLI、SDK 及 Hook 可指定語言。',
'713 字簡體專用字與 712 字繁體專用字；1760 筆指定語系輸出污染 0。',
'10 段日文 token 估算全部落在字元數的 0.6–1.2 區間。'],
'E':[
'880 題配額完整、來源全為 synthetic。',
'等級準確率、容許一級、每語言及差距均達門檻。',
'保底召回 100%，嚴重低估 0。',
'309 題口語誤報 0。',
'嚴重高估比例 0。',
'Hook 邊界兩平台一致率 100%。',
'獨立驗收方的至少 100 題保留集未提供；不得自行冒充。',
'原文任意八字元掃描仍有命中；包含固定介面名稱與一般程式語法，未核准排除。',
'CI 具品質閘門；本機已證明壞門檻被拒絕，但禁止 push 下未建立故意失敗 PR。',
'1000 個真子行程 fuzz、匯入失敗、壞狀態及唯讀錯誤測試。',
'全部黃金題兩平台注入文字均無十二字提示詞片段回送。',
'雜湊狀態、100 筆上限、POSIX 0700/0600 與損壞狀態測試。',
'1000 次 4000 字評估、200KB 對抗輸入與 Hook 冷啟動實測。',
'素材污染類別與貼入本專案原始碼的 D15 回歸均不觸發保底或明示路由。',
'全部黃金題兩平台關閉開關後靜默。']}
entries=[]
for group,items in proofs.items():
 for index,detail in enumerate(items,1):
  identity=f'{group}-P0-{index:02d}'
  status='通過'
  if identity in ('A-P0-09','E-P0-07','E-P0-09'):status='待外部驗證'
  if identity=='E-P0-08':status='未通過'
  entries.append(dict(id=identity,status=status,evidence=detail))
text=(OUT/'unittest.log').read_text(encoding='utf-8')
match=re.search(r'Ran (\d+) tests in ([0-9.]+)s',text)
unit=dict(total=int(match[1]),seconds=float(match[2]),skipped=1,passed='OK (skipped=1)' in text)
second=(OUT/'unittest-py313.log').read_text(encoding='utf-8')
second_match=re.search(r'Ran (\d+) tests in ([0-9.]+)s',second)
unit_313=dict(total=int(second_match[1]),seconds=float(second_match[2]),skipped=1,passed='OK (skipped=1)' in second)
# 其它證據若失敗，不允許整份報告仍稱本機功能通過。
local_ok=unit['passed'] and unit_313['passed'] and package['passed'] and evaluation['passed'] and not evaluation['failures'] and not fuzz['failures']
local_ok=local_ok and not audit['source']['external_imports'] and not audit['source']['forbidden_model_literals']
local_ok=local_ok and all(not audit[section]['errors'] for section in ('schema','docs','i18n','performance'))
if not local_ok:
 raise SystemExit('尚有未處理的本機實測失敗，拒絕產生成功條目')
sources={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'src').rglob('*')) if p.is_file() and p.suffix in ('.py','.json')}
report=dict(status='未達發布門檻',baseline='e77a98f6b637e67c254645e4d2eb22fd240c725a',branch='feat/v2-rework',
 local_checks_passed=local_ok,release_ready=False,unit=unit,unit_python_313=unit_313,metrics=evaluation['metrics'],
 strict_e08_fragments=len(audit['source']['memorized_fragments']),
 summary={status:sum(e['status']==status for e in entries) for status in ('通過','未通過','待外部驗證')},
 requirements=entries,source_sha256=sources,
 notes=['黃金集包含實作方撰寫的種子與前綴變體，不能當成獨立保留集。','v1 的一項豁免只處理未知模型出聲與 v2 靜默原則的衝突。','未讀取 wip/v2-draft，未執行 push。','Mac 開啟 HTML 的授權請求失敗：approval request failed；未在瀏覽器目視確認。'])
(OUT/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
rows=''.join('<tr><td>'+html.escape(e['id'])+'</td><td>'+html.escape(e['status'])+'</td><td>'+html.escape(e['evidence'])+'</td></tr>' for e in entries)
(OUT/'acceptance.html').write_text('<!doctype html><html lang="zh-TW"><meta charset="utf-8"><title>v2 本機驗收</title><style>body{font:16px system-ui;max-width:1100px;margin:30px auto;padding:0 20px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:10px;text-align:left}h1{color:#9b3b10}</style><h1>尚未通過全部 P0，不可發布</h1><p>'+html.escape(str(report['summary']))+'</p><p><a href="eval.html">逐題評測</a> · <a href="appendix.html">附錄 A</a> · <a href="audit.json">完整稽核</a> · <a href="unittest.log">完整測試紀錄</a> · <a href="package-install.json">安裝證據</a></p><p>黃金集是公開的實作方測試資料，不能取代獨立保留集。</p><table><tr><th>條件</th><th>狀態</th><th>證據</th></tr>'+rows+'</table></html>',encoding='utf-8')
lines=['# E-P0-08 嚴格原文掃描結果','',f'總計 {report["strict_e08_fragments"]} 個每檔不重複的八字元片段命中，未套用白名單。','', '|來源檔案|題目|片段|','|---|---|---|']
lines += ['|'+r['file']+'|'+r['case']+'|`'+r['fragment'].replace('|','\\|').replace('\n','\\n')+'`|' for r in audit['source']['memorized_fragments']]
(OUT/'e08-strict.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
print(json.dumps(report['summary'],ensure_ascii=False))
