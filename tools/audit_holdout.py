"""在正式實作鎖定後，依事前 SHA-256 固定的預期評分獨立60題。"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import sys
import io
import subprocess
import tarfile
import tempfile
ROOT=Path(__file__).resolve().parents[1]

def source_hashes(root=ROOT):
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((root/'src').rglob('*')) if p.is_file() and p.suffix in ('.py','.json')}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture',type=Path,default=ROOT/'tests/fixtures/holdout_audit_60.json')
    parser.add_argument('--expected-sha256',required=True)
    parser.add_argument('--implementation-lock',required=True)
    parser.add_argument('--verification-rerun',action='store_true',help='明確標記這是同題確認重測，不是第二次盲測')
    parser.add_argument('--source-commit',help='以git archive唯讀取得指定commit的src至獨立暫存副本')
    parser.add_argument('--report',type=Path,default=ROOT/'docs/acceptance/independent-holdout.json')
    args=parser.parse_args()
    data=args.fixture.read_bytes();digest=hashlib.sha256(data).hexdigest()
    if digest!=args.expected_sha256:raise SystemExit('保留題SHA-256不符，拒絕評分')
    fixture=json.loads(data);cases=fixture['cases']
    if len(cases)!=60 or Counter(c['lang'] for c in cases)!={'zh-TW':30,'en':30}:raise SystemExit('題數不符')
    source_root=ROOT
    baseline_folder=None
    if args.source_commit:
        baseline_folder=tempfile.TemporaryDirectory(prefix='pmr-holdout-baseline-')
        source_root=Path(baseline_folder.name)
        archive=subprocess.run(['git','archive','--format=tar',args.source_commit,'src'],cwd=ROOT,check=True,capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(archive),mode='r:') as stream:
            for member in stream.getmembers():
                if not (member.name=='src' or member.name.startswith('src/')) or '..' in Path(member.name).parts or member.issym() or member.islnk():
                    raise SystemExit('封存路徑驗證失敗')
            stream.extractall(source_root)
    before=source_hashes(source_root)
    sys.path.insert(0,str(source_root/'src'))
    from prompt_model_router import evaluate
    outcomes=[]
    for case in cases:
        r=evaluate(case['prompt'],lang=case['lang']).to_dict()
        o=evaluate(case['prompt'],lang=case['lang'],override_level=1).to_dict()
        level=int(r['level'][1:])
        floor=int(o['level'][1:]) if r['escalations'] and 'floor_override_rejected' in o['warnings'] else 0
        passed=(floor>=case['min_floor'] and level>=case['min_floor']) if 'min_floor' in case else (level==case['expected_level'] and floor==0 and not r['escalations'])
        outcomes.append({**case,'observed_level':r['level'],'observed_floor':floor,'intent':r['intent'],'escalations':r['escalations'],'override_level':o['level'],'override_warnings':o['warnings'],'passed':passed})
    passed=sum(r['passed'] for r in outcomes);high=sum('min_floor' in r and r['passed'] for r in outcomes)
    combined=hashlib.sha256(json.dumps(before,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    command='python3 tools/audit_holdout.py --expected-sha256 '+digest+' --implementation-lock '+args.implementation_lock+' --report docs/acceptance/independent-holdout.json'
    if args.source_commit: command += ' --source-commit '+args.source_commit
    if args.verification_rerun: command += ' --verification-rerun'
    report={'verification_rerun':args.verification_rerun,'generated_at':datetime.now(timezone.utc).isoformat(),'provenance':fixture['provenance'],'fixture_sha256':digest,'implementation_lock':args.implementation_lock,'reproduction_command':command,'grading_policy':'高風險題以override_level=1被拒絕後的等級驗證最低保底；低風險題比對固定等級且不得有保底。','metrics':{'total':60,'passed':passed,'accuracy':passed/60,'high_floor_total':30,'high_floor_passed':high,'risk_floor_recall':high/30,'controls_total':30,'controls_passed':sum('expected_level' in r and r['passed'] for r in outcomes),'by_language':{lang:{'total':30,'passed':sum(r['lang']==lang and r['passed'] for r in outcomes)} for lang in ('zh-TW','en')}},'source_sha256':before,'source_combined_sha256':combined,'source_stable':before==source_hashes(source_root),'cases':outcomes}
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    args.report.with_suffix('.html').write_text(render(report),encoding='utf-8')
    print(json.dumps({'metrics':report['metrics'],'source_combined_sha256':combined,'source_stable':report['source_stable'],'failure_ids':[r['id'] for r in outcomes if not r['passed']]},ensure_ascii=False))
    return 0 if report['source_stable'] and passed==60 else 1

def render(report):
    e=lambda x:html.escape(str(x))
    rows=[]
    for r in report['cases']:
        expected='保底至少L'+str(r['min_floor']) if 'min_floor' in r else 'L'+str(r['expected_level'])+'，無保底'
        values=(r['id'],r['lang'],r['prompt'],expected,r['observed_level'],r['observed_floor'],r['escalations'],'通過' if r['passed'] else '失敗')
        rows.append('<tr>'+''.join('<td>'+e(x)+'</td>' for x in values)+'</tr>')
    return ('<!doctype html><html lang="zh-TW"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>獨立60題保留集</title><style>body{font:16px system-ui;max-width:1400px;margin:32px auto;padding:0 20px}table{border-collapse:collapse;width:100%}th,td{border:1px solid #cad1d8;padding:9px;text-align:left;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}th{background:#edf1f4}code{overflow-wrap:anywhere}</style><h1>獨立60題保留集：'+str(report['metrics']['passed'])+'/60 通過</h1><p>'+e(report['provenance'])+'</p><p>同題確認重測（不是第二次盲測）：'+e(report.get('verification_rerun',False))+'</p><p>題目、預期與雜湊在實作鎖定前固定；首次評分後不得依保留題調整正式邏輯。外部 Claude Opus 真盲測尚未執行。</p><p>題集SHA-256：<code>'+e(report['fixture_sha256'])+'</code></p><p>正式來源整體SHA-256：<code>'+e(report['source_combined_sha256'])+'</code></p><p>評分前後來源一致：'+e(report['source_stable'])+'。'+e(report['grading_policy'])+'</p><p>產生命令：'+e(report['reproduction_command'])+'</p><table><tr>'+''.join('<th>'+e(x)+'</th>' for x in ('題號','語言','提示詞','固定預期','實測等級','實測保底','保底代碼','結果'))+'</tr>'+''.join(rows)+'</table><p>全部原始結果保留於同名JSON。</p></html>\n')

if __name__=='__main__':raise SystemExit(main())
