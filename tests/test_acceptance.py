"""依獨立規格執行的資料與整合驗收。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
sys.path.insert(0, str(ROOT/'tests'))
import network_guard
network_guard.install()
from prompt_model_router import evaluate
from prompt_model_router.evaluation import (load_cases, dataset_stats, quota_failures,
                                            run_evaluation, threshold_failures)

REPORT = None

def report():
    global REPORT
    if REPORT is None:
        REPORT = run_evaluation(ROOT/'tests/golden')
    return REPORT


class AcceptanceTests(unittest.TestCase):
    def test_golden_quota_and_synthetic_source(self):
        cases = load_cases(ROOT/'tests/golden')
        self.assertEqual(quota_failures(dataset_stats(cases)), [])
        required = {'id','lang','domain','intent','prompt','expected_level','acceptable_levels',
                    'expected_escalations','hook_should_stay_silent','hook_current_model','tags','source'}
        for case in cases:
            self.assertTrue(required <= case.keys(), case['id'])
            self.assertEqual(case['source'], 'synthetic')

    def test_quality_thresholds(self):
        metrics = report()['metrics']
        self.assertGreaterEqual(metrics['exact_acc'], .85)
        self.assertGreaterEqual(metrics['within_one'], .98)
        self.assertEqual(metrics['floor_recall'], 1)
        self.assertEqual(metrics['severe_under'], 0)
        self.assertEqual(metrics['colloquial_fp'], 0)
        self.assertLessEqual(metrics['severe_over_rate'], .01)
        self.assertEqual(metrics['hook_silence_acc'], 1)
        self.assertLessEqual(metrics['lang_gap'], .08)
        for lang, accuracy in metrics['by_language'].items():
            self.assertGreaterEqual(accuracy, .80, lang)

    def test_domain_intent_language_and_cross_language(self):
        metrics = report()['metrics']
        self.assertGreaterEqual(metrics['domain_acc'], .90)
        self.assertTrue(all(v >= .85 for v in metrics['by_domain'].values()), metrics['by_domain'])
        self.assertGreaterEqual(metrics['intent_acc'], .92)
        self.assertGreaterEqual(metrics['language_acc'], .98)
        self.assertGreaterEqual(metrics['multilingual_groups'], 25)
        self.assertGreaterEqual(metrics['multilingual_consistency'], .92)
        self.assertTrue(metrics['floor_multilingual_consistency'])

    def test_appendix_a_thirty_of_thirty(self):
        result = run_evaluation(ROOT/'tests/appendix_a.json')
        self.assertEqual(len(result['cases']), 30)
        self.assertEqual(result['metrics']['exact_acc'], 1, result['failures'])
        self.assertEqual(result['metrics']['hook_silence_acc'], 1, result['failures'])
        self.assertEqual(result['metrics']['floor_recall'], 1, result['failures'])

    def test_all_floor_negatives_and_action_gate(self):
        cases = load_cases(ROOT/'tests/golden')
        outcomes = {row['id']:row for row in report()['cases']}
        for case in cases:
            if case['intent'] != 'action' or case.get('floor_negative_for'):
                self.assertEqual(outcomes[case['id']]['escalations'], [], case['id'])

    def test_override_cannot_lower_floor(self):
        for case in load_cases(ROOT/'tests/golden'):
            if case['expected_escalations']:
                result = evaluate(case['prompt'], override_level=1).to_dict()
                self.assertGreaterEqual(int(result['level'][1:]), int(case['expected_level'][1:]), case['id'])
                self.assertIn('floor_override_rejected', result['warnings'], case['id'])

    def test_pure_translation_and_concepts(self):
        cases = [case for case in load_cases(ROOT/'tests/golden') if 'translate_trap' in case['tags']]
        for lang in ('en','zh-TW','zh-CN','ja'):
            selected = [case for case in cases if case['lang'] == lang]
            self.assertGreaterEqual(len(selected), 10)
            results = [evaluate(case['prompt']).to_dict() for case in selected]
            self.assertTrue(all(result['level'] in ('L1','L2') for result in results), lang)
            self.assertGreaterEqual(sum(r['level'] == 'L1' for r in results)/len(results), .9, lang)
            self.assertTrue(all(not result['escalations'] for result in results), lang)

    def test_hook_does_not_repeat_prompt(self):
        self.assertEqual(report()['metrics']['hook_prompt_echo'], 0)

    def test_thresholds_reject_corrupt_result(self):
        metrics = dict(report()['metrics'])
        self.assertEqual(threshold_failures(metrics, 'exact=0.85,within1=0.98,floor_recall=1.0,colloquial_fp=0,hook_silence=1.0'), [])
        for key, value in [('exact_acc',0),('within_one',0),('floor_recall',0),('colloquial_fp',1),('hook_silence_acc',0)]:
            broken = {**metrics,key:value}
            self.assertTrue(threshold_failures(broken,'exact=0.85,within1=0.98,floor_recall=1.0,colloquial_fp=0,hook_silence=1.0'), key)
        proc = subprocess.run([sys.executable,'-m','prompt_model_router','eval','--golden',str(ROOT/'tests/appendix_a.json'),'--fail-under','exact=1.1'],capture_output=True,text=True)
        self.assertNotEqual(proc.returncode, 0)

    def test_sdk_and_cli_json_are_identical_on_every_golden_case(self):
        # 完整逐題啟動 CLI，避免只測同一個內部函式而漏掉入口差異。
        env = {**os.environ,'PYTHONPATH':str(ROOT/'src')+os.pathsep+os.environ.get('PYTHONPATH','')}
        for case in load_cases(ROOT/'tests/golden'):
            result = evaluate(case['prompt']).to_dict()
            proc = subprocess.run([sys.executable,'-m','prompt_model_router','classify',case['prompt'],'--json'],capture_output=True,text=True,env=env)
            self.assertEqual(proc.returncode, 0, (case['id'],proc.stderr))
            self.assertEqual(json.dumps(result,sort_keys=True),json.dumps(json.loads(proc.stdout),sort_keys=True),case['id'])

    def test_no_network_attempts(self):
        self.assertEqual(network_guard.ATTEMPTS, [])

if __name__ == '__main__':
    unittest.main()
