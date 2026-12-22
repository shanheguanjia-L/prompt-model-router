"""以標準函式庫獨立檢查相依、資料邊界、結構與效能。"""
from __future__ import annotations
import argparse
import ast
from datetime import date
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
FORBIDDEN = ('opus','sonnet','haiku','gemini','flash','gpt-','o3','qwen','llama','deepseek','mistral','grok','kimi','glm')
# 這個字也是工具與環境變數的名稱，後面接連字號或版本數字才是模型型號。
MODEL_FORM = {'gemini': r'gemini(?:-|[ _]?\d)'}


def model_literals(text):
    return [(text[:match.start()].count('\n')+1, forbidden) for forbidden in FORBIDDEN
            for match in re.finditer(MODEL_FORM.get(forbidden, re.escape(forbidden)), text, re.I)]


def validate_schema(value, schema, location='$'):
    """驗證本專案 schema 採用的全部 JSON Schema 關鍵字；未知斷言拒絕。"""
    errors = []
    known = {'$schema','$id','title','description','type','required','properties','items','enum','const',
             'minimum','maximum','minLength','maxLength','pattern','format','additionalProperties'}
    unknown = set(schema)-known
    if unknown:
        return [location+':unsupported:'+','.join(sorted(unknown))]
    expected = schema.get('type')
    types = {'object':dict,'array':list,'string':str,'integer':int,'number':(int,float),'boolean':bool,'null':type(None)}
    if expected and (not isinstance(value,types[expected]) or expected in ('integer','number') and isinstance(value,bool)):
        return [location+':type']
    if 'enum' in schema and value not in schema['enum']:
        errors.append(location+':enum')
    if 'const' in schema and value != schema['const']:
        errors.append(location+':const')
    if isinstance(value,dict):
        errors.extend(location+':missing:'+key for key in schema.get('required',[]) if key not in value)
        properties = schema.get('properties',{})
        for key,item in value.items():
            if key in properties:
                errors.extend(validate_schema(item,properties[key],location+'.'+key))
            elif schema.get('additionalProperties') is False:
                errors.append(location+':additional:'+key)
    elif isinstance(value,list):
        for i,item in enumerate(value):
            errors.extend(validate_schema(item,schema.get('items',{}),location+'['+str(i)+']'))
    elif isinstance(value,str):
        if len(value) < schema.get('minLength',0) or len(value) > schema.get('maxLength',float('inf')):
            errors.append(location+':length')
        if 'pattern' in schema and not re.search(schema['pattern'],value):
            errors.append(location+':pattern')
        if schema.get('format') == 'date':
            try:
                date.fromisoformat(value)
            except ValueError:
                errors.append(location+':date')
    elif isinstance(value,(int,float)):
        if value < schema.get('minimum',-float('inf')) or value > schema.get('maximum',float('inf')):
            errors.append(location+':bounds')
    return errors


def source_audit():
    imports, literals = [], []
    # CI 與獨立報告共用同一掃描器，包含全部資料詞典。
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from tools.audit_acceptance_boundaries import fixture_prompts, overlap_audit
    cases, _ = fixture_prompts(ROOT)
    overlap = overlap_audit(ROOT, cases)
    for path in sorted((ROOT/'src').rglob('*')):
        if not path.is_file() or '__pycache__' in path.parts:
            continue
        if path.suffix not in ('.py','.json'):
            continue
        text = path.read_text(encoding='utf-8')
        if path.suffix == '.py':
            literals.extend(dict(file=str(path.relative_to(ROOT)),line=line,token=token) for line, token in model_literals(text))
            for node in ast.walk(ast.parse(text)):
                names = [alias.name for alias in node.names] if isinstance(node,ast.Import) else [node.module] if isinstance(node,ast.ImportFrom) and not node.level else []
                for name in names:
                    if name and name.split('.')[0] not in sys.stdlib_module_names | {'prompt_model_router'}:
                        imports.append(dict(file=str(path.relative_to(ROOT)),line=node.lineno,name=name))
    memorized = []
    for kind in ('chinese_8', 'english_3_words'):
        for hit in overlap[kind]:
            memorized.append({**hit, 'kind': kind, 'case': ', '.join(hit['cases'])})
    for hit in overlap['case_id_literals']:
        memorized.append({**hit, 'kind': 'case_id_literal', 'case': '題號字面',
                          'fragment': hit['literal']})
    return dict(external_imports=imports,forbidden_model_literals=literals,memorized_fragments=memorized)


def schema_audit():
    from prompt_model_router import evaluate, __version__
    from prompt_model_router.evaluation import load_cases
    data = json.loads((ROOT/'src/prompt_model_router/data/models.json').read_text(encoding='utf-8'))
    model_schema = json.loads((ROOT/'schema/models.v2.json').read_text(encoding='utf-8'))
    result_schema = json.loads((ROOT/'schema/result.v2.json').read_text(encoding='utf-8'))
    errors=[]
    ids=set()
    token_tiers={}
    for entry in data['models']:
        errors.extend(entry['id']+':'+error for error in validate_schema(entry,model_schema))
        if entry['id'] in ids:
            errors.append('duplicate_model_id:'+entry['id'])
        ids.add(entry['id'])
        tokens=tuple(sorted(entry['match']['tokens']))
        if tokens and tokens in token_tiers and token_tiers[tokens] != entry['tier']:
            errors.append('token_tier_conflict:'+entry['id'])
        token_tiers[tokens]=entry['tier']
    cases=load_cases(ROOT/'tests/golden')
    for case in cases:
        result=evaluate(case['prompt']).to_dict()
        errors.extend(case['id']+':'+error for error in validate_schema(result,result_schema))
        if result.get('router_version') != __version__:
            errors.append(case['id']+':router_version')
    return dict(model_count=len(data['models']),result_count=len(cases),errors=errors)


def documentation_audit():
    errors=[]
    pages=[ROOT/'README.md',ROOT/'README.zh-TW.md']
    text=pages[0].read_text(encoding='utf-8')
    stripped=re.sub(r'```.*?```','',text,flags=re.S)
    cjk=len(re.findall(r'[\u3400-\u9fff]',stripped))
    ratio=cjk/max(1,len(stripped))
    if ratio >= .05:
        errors.append('english_readme_cjk_ratio')
    headings=[len(re.findall(r'^## ',p.read_text(encoding='utf-8'),re.M)) for p in pages]
    if len(set(headings)) != 1:
        errors.append('readme_heading_count')
    for page in pages+list((ROOT/'docs').rglob('*.md')):
        content=re.sub(r'```.*?```','',page.read_text(encoding='utf-8'),flags=re.S)
        for target in re.findall(r'\]\(([^)]+)\)',content):
            target=target.strip('<>').split(' "',1)[0]
            parsed=urlsplit(target)
            if parsed.scheme or target.startswith('#'):
                continue
            local=page.parent/unquote(parsed.path)
            if not local.exists():
                errors.append(str(page.relative_to(ROOT))+':'+target)
    return dict(english_cjk_ratio=ratio,readme_h2_counts=headings,errors=errors)


def localization_audit():
    folder=ROOT/'src/prompt_model_router/i18n'
    catalogs={language:json.loads((folder/(language+'.json')).read_text(encoding='utf-8'))
              for language in ('en','zh-TW','zh-CN','ja')}
    keys=set(catalogs['en'])
    missing={language:sorted(keys-set(content)) for language,content in catalogs.items()}
    # 專用字來源與正規化共用同一字典，避免兩套對照漂移。
    mapping_path=ROOT/'src/prompt_model_router/data/lexicon/normalization.json'
    if mapping_path.exists():
        mapping=json.loads(mapping_path.read_text(encoding='utf-8'))
        simplified=set(mapping.get('simplified_only', ''))
        traditional=set(mapping.get('traditional_only', ''))
    else:
        simplified,traditional=set(),set()
    # 兼容字、異體字或一簡多繁不是專用字，交集不能當成污染。
    simple_only=simplified-traditional
    traditional_only=traditional-simplified
    tw=json.dumps(catalogs['zh-TW'],ensure_ascii=False)
    cn=json.dumps(catalogs['zh-CN'],ensure_ascii=False)
    contaminated_tw=sorted(simple_only&set(tw))
    contaminated_cn=sorted(traditional_only&set(cn))
    from prompt_model_router import evaluate
    from prompt_model_router.evaluation import load_cases
    output_contamination = []
    for case in load_cases(ROOT/'tests/golden'):
        for language, forbidden in (('zh-TW',simple_only),('zh-CN',traditional_only)):
            output = json.dumps(evaluate(case['prompt'],lang=language).to_dict(),ensure_ascii=False)
            hits = sorted(forbidden & set(output))
            if hits:
                output_contamination.append(dict(id=case['id'],lang=language,characters=hits))
    errors=[]
    if any(missing.values()): errors.append('missing_locale_key')
    if len(simple_only)<300: errors.append('exclusive_character_inventory_below_300')
    if contaminated_tw: errors.append('simplified_in_traditional')
    if contaminated_cn: errors.append('traditional_in_simplified')
    if output_contamination: errors.append('output_script_contamination')
    return dict(missing_keys=missing,simplified_exclusive_count=len(simple_only),traditional_exclusive_count=len(traditional_only),
                zh_tw_contamination=contaminated_tw,zh_cn_contamination=contaminated_cn,
                output_samples=2*len(load_cases(ROOT/'tests/golden')),output_contamination=output_contamination,errors=errors)


def performance_audit():
    from prompt_model_router import evaluate
    lengths=[]
    # 非題庫內容；長度接近 4000 字元，避免只測空字串。
    prompt=('請整理範例資料的各項內容與步驟，並標示需要補充的細節。'*160)[:4000]
    evaluate(prompt)
    for _ in range(1000):
        start=time.perf_counter()
        evaluate(prompt)
        lengths.append((time.perf_counter()-start)*1000)
    p95=sorted(lengths)[949]
    adversarial=[]
    for text in ('併發'*50000,'a'*200000+'!',('```\n'*40000)+'請整理'):
        start=time.perf_counter()
        evaluate(text)
        adversarial.append(time.perf_counter()-start)
    env={**os.environ,'PYTHONPATH':str(ROOT/'src')+os.pathsep+os.environ.get('PYTHONPATH','')}
    cold=[]
    for _ in range(20):
        start=time.perf_counter()
        subprocess.run([sys.executable,'-m','prompt_model_router','hook','--test','ok'],capture_output=True,check=True,env=env)
        cold.append((time.perf_counter()-start)*1000)
    cold_p95=sorted(cold)[18]
    errors=[]
    if p95>=20: errors.append('evaluate_p95')
    if any(value>=1 for value in adversarial): errors.append('adversarial_max')
    if cold_p95>=250: errors.append('hook_cold_p95')
    return dict(evaluate_runs=1000,evaluate_p95_ms=p95,adversarial_seconds=adversarial,
                hook_cold_runs=20,hook_cold_p95_ms=cold_p95,errors=errors)


def run_audit(performance=True):
    results=dict(source=source_audit(),schema=schema_audit(),docs=documentation_audit(),i18n=localization_audit())
    if performance:
        results['performance']=performance_audit()
    results['passed']=not any(results['source'].values()) and all(not item.get('errors') for key,item in results.items() if key!='source' and isinstance(item,dict))
    return results


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--report',default='out/audit.json')
    parser.add_argument('--skip-performance',action='store_true')
    args=parser.parse_args()
    result=run_audit(not args.skip_performance)
    path=Path(args.report)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result['passed'] else 1

if __name__=='__main__':
    raise SystemExit(main())
