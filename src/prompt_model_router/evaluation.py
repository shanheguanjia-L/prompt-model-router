"""離線評測；標註僅由測試資料讀取，分類器不會讀取題庫。"""
from __future__ import annotations

from collections import Counter, defaultdict
import html
import json
from pathlib import Path
import tempfile
from typing import Any


def load_cases(path: str | Path) -> list[dict[str, Any]]:
    location = Path(path)
    files = sorted(location.glob('*.jsonl')) if location.is_dir() else [location]
    cases = []
    for file in files:
        text = file.read_text(encoding='utf-8')
        if file.suffix == '.json':
            cases.extend(json.loads(text))
        else:
            cases.extend(json.loads(line) for line in text.splitlines() if line.strip())
    if not cases:
        raise ValueError('empty_dataset')
    ids = [case['id'] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError('duplicate_case_id')
    return cases


def dataset_stats(cases: list[dict[str, Any]]) -> dict[str, Any]:
    counts = lambda field: dict(sorted(Counter(case[field] for case in cases).items()))
    positive: Counter[str] = Counter()
    negative: Counter[str] = Counter()
    for case in cases:
        positive.update(case.get('expected_escalations', []))
        negative.update(case.get('floor_negative_for', []))
    tags = Counter(tag for case in cases for tag in case.get('tags', []))
    return dict(total=len(cases), languages=counts('lang'), domains=counts('domain'),
                levels=counts('expected_level'), intents=counts('intent'),
                tags=dict(sorted(tags.items())), floor_positive=dict(positive),
                floor_negative=dict(negative),
                synthetic=all(case.get('source') == 'synthetic' for case in cases))


def quota_failures(stats: dict[str, Any]) -> list[str]:
    failures = []
    if stats['total'] < 400:
        failures.append('total')
    for language in ('en', 'zh-TW', 'zh-CN', 'ja'):
        if stats['languages'].get(language, 0) < 80:
            failures.append('language:' + language)
    for domain in ('coding', 'writing', 'analysis', 'business_legal', 'product_design', 'general'):
        if stats['domains'].get(domain, 0) < 50:
            failures.append('domain:' + domain)
    for level in ('L1', 'L2', 'L3', 'L4'):
        if stats['levels'].get(level, 0) < 60:
            failures.append('level:' + level)
    for tag, minimum in (('colloquial', 80), ('substring_trap', 40), ('translate_trap', 40),
                         ('material_contamination', 20), ('short_deep', 30), ('hook_boundary', 40)):
        if stats['tags'].get(tag, 0) < minimum:
            failures.append('tag:' + tag)
    for floor in ('db_schema_change', 'auth_security', 'concurrency_heisenbug',
                  'prod_destructive', 'money_logic', 'high_stakes_architecture',
                  'public_liability_statement', 'financial_decision', 'contract_legal_review',
                  'tax_compliance', 'privacy_minors_payment', 'health_safety_advice'):
        for side in ('positive', 'negative'):
            if stats['floor_' + side].get(floor, 0) < 5:
                failures.append('floor_' + side + ':' + floor)
    if not stats['synthetic']:
        failures.append('source')
    return failures


def threshold_failures(metrics: dict[str, Any], specification: str | dict | None) -> list[str]:
    if specification is None:
        return []
    aliases = {'exact': 'exact_acc', 'within1': 'within_one', 'hook_silence': 'hook_silence_acc'}
    if isinstance(specification, str):
        values = {}
        for item in specification.split(','):
            key, value = item.split('=', 1)
            values[key.strip()] = float(value)
    else:
        values = specification
    failures = []
    for name, value in values.items():
        key = aliases.get(name, name)
        if key not in metrics:
            raise ValueError('unknown_metric:' + key)
        maximum = key in ('colloquial_fp', 'severe_under', 'severe_over_rate', 'lang_gap')
        if (metrics[key] > value if maximum else metrics[key] < value):
            failures.append(key)
    return failures


def _contains_fragment(text: str, prompt: str, size: int = 12) -> bool:
    return any(prompt[i:i + size] in text for i in range(max(0, len(prompt) - size + 1)))


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _strings(child)


def run_evaluation(golden: str | Path, report: str | Path | None = None,
                   stats: bool = False, fail_under: str | dict | None = None) -> dict[str, Any]:
    from . import evaluate
    from .hook import handle_payload

    cases = load_cases(golden)
    outcomes = []
    totals: Counter[str] = Counter()
    language_totals: Counter[str] = Counter()
    language_correct: Counter[str] = Counter()
    domain_correct: Counter[str] = Counter()
    domain_totals: Counter[str] = Counter()
    seed_levels: dict[str, list[str]] = defaultdict(list)
    seed_risky: set[str] = set()
    with tempfile.TemporaryDirectory(prefix='pmr-eval-') as temporary:
        state_dir = Path(temporary)/'state'
        off_file = Path(temporary)/'off'
        for case in cases:
            result = evaluate(case['prompt'], current_model=case.get('hook_current_model')).to_dict()
            predicted = int(result['level'][1:])
            expected = int(case['expected_level'][1:])
            floors = case.get('expected_escalations', [])
            actual_floors = result.get('escalations', [])
            exact = predicted == expected
            within = result['level'] in case.get('acceptable_levels', []) or abs(predicted - expected) <= 1
            floor_hit = all(floor in actual_floors for floor in floors) and predicted >= expected
            outputs = []
            for platform in ('claude', 'antigravity'):
                payload = ({'hook_event_name':'UserPromptSubmit', 'session_id':case['id'],
                            'prompt':case['prompt'], 'model':case.get('hook_current_model')}
                           if platform == 'claude' else
                           {'hookEventName':'PreInvocation', 'conversationId':case['id'],
                            'invocationNum':1, 'lastUserInput':case['prompt'],
                            'modelName':case.get('hook_current_model')})
                raw = handle_payload(payload, state_dir=state_dir, off_file=off_file)
                parsed = json.loads(raw) if raw else {}
                outputs.append((not bool(parsed), parsed))
            silent = outputs[0][0]
            hook_ok = all(s == case['hook_should_stay_silent'] for s, _ in outputs)
            echo = any(_contains_fragment(value, case['prompt']) for _, parsed in outputs for value in _strings(parsed))
            totals['exact'] += exact
            totals['within'] += within
            totals['floor_cases'] += bool(floors)
            totals['floor_correct'] += bool(floors) and floor_hit
            totals['severe_under'] += expected - predicted >= 2
            totals['severe_over'] += predicted - expected >= 2
            totals['intent'] += result.get('intent') == case['intent']
            totals['language'] += result.get('input_lang') == case['lang']
            totals['domain'] += result.get('domain') == case['domain']
            totals['hook_echo'] += echo
            if 'colloquial' in case.get('tags', []):
                totals['colloquial_fp'] += predicted >= 3 or bool(actual_floors) or not silent
            if 'hook_boundary' in case.get('tags', []):
                totals['hook_cases'] += 1
                totals['hook_correct'] += hook_ok
            language_totals[case['lang']] += 1
            language_correct[case['lang']] += exact
            domain_totals[case['domain']] += 1
            domain_correct[case['domain']] += result.get('domain') == case['domain']
            group = case.get('seed_group')
            if group:
                seed_levels[group].append(result['level'])
                if floors:
                    seed_risky.add(group)
            outcomes.append(dict(id=case['id'], expected=case['expected_level'],
              predicted=result['level'], exact=exact, within_one=within, floor_hit=floor_hit,
              hook_correct=hook_ok, hook_silent=silent, prompt_echo=echo,
              domain=result.get('domain'), expected_domain=case['domain'],
              intent=result.get('intent'), expected_intent=case['intent'],
              input_lang=result.get('input_lang'), lang=case['lang'],
              signals=result.get('signals', []), escalations=actual_floors))
    length = len(cases)
    by_language = {key:language_correct[key]/value for key,value in language_totals.items()}
    groups = {key:value for key,value in seed_levels.items() if len(value) == 4}
    metrics = dict(exact_acc=totals['exact']/length, within_one=totals['within']/length,
      floor_recall=totals['floor_correct']/totals['floor_cases'] if totals['floor_cases'] else 1.0,
      colloquial_fp=totals['colloquial_fp'], severe_under=totals['severe_under'],
      severe_over_rate=totals['severe_over']/length,
      hook_silence_acc=totals['hook_correct']/totals['hook_cases'] if totals['hook_cases'] else 1.0,
      lang_gap=max(by_language.values())-min(by_language.values()),
      by_language=by_language, domain_acc=totals['domain']/length,
      by_domain={key:domain_correct[key]/value for key,value in domain_totals.items()},
      intent_acc=totals['intent']/length, language_acc=totals['language']/length,
      hook_prompt_echo=totals['hook_echo'],
      multilingual_groups=len(groups),
      multilingual_consistency=sum(len(set(v)) == 1 for v in groups.values())/len(groups) if groups else 1.0,
      floor_multilingual_consistency=all(len(set(groups[k])) == 1 for k in seed_risky if k in groups))
    rejected = threshold_failures(metrics, fail_under)
    statistics = dataset_stats(cases)
    output = dict(schema_version='2.0', metrics=metrics, stats=statistics,
      quota_failures=quota_failures(statistics), cases=outcomes,
      failures=[row['id'] for row in outcomes if not row['exact'] or not row['floor_hit'] or not row['hook_correct']],
      threshold_failures=rejected, passed=not rejected)
    if stats:
        output['passed'] = output['passed'] and not output['quota_failures']
    if report:
        target = Path(report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(output, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        columns = ('id','expected','predicted','exact','domain','intent','signals','escalations')
        rows = ''.join('<tr style="background:'+('white' if row['exact'] and row['hook_correct'] else '#fff0ed')+'">'+''.join('<td>'+html.escape(str(row[key]))+'</td>'
                for key in columns)+'</tr>' for row in outcomes)
        header = '<tr>'+''.join('<th>'+key+'</th>' for key in columns)+'</tr>'
        target.with_suffix('.html').write_text('<!doctype html><meta charset="utf-8">'
            '<title>prompt-model-router</title><style>body{font:14px system-ui}td,th{padding:8px;border:1px solid #ccc}table{border-collapse:collapse}</style>'
            '<pre>'+html.escape(json.dumps(metrics,ensure_ascii=False,indent=2))+'</pre><table>'+header+rows+'</table>',encoding='utf-8')
    return output
