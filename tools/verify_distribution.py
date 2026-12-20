"""於乾淨環境安裝產物，驗證離線入口與額外相依數。"""
import argparse,json,os,subprocess,sys,tempfile
from pathlib import Path
parser=argparse.ArgumentParser()
parser.add_argument('--python',default=sys.executable)
args=parser.parse_args()
root=Path(__file__).resolve().parents[1]; report={}
with tempfile.TemporaryDirectory(prefix='pmr-wheel-') as d:
 envdir=Path(d)/'env'
 subprocess.run([args.python,'-m','venv',str(envdir)],check=True,capture_output=True)
 py=envdir/('Scripts/python.exe' if os.name=='nt' else 'bin/python'); cli=envdir/('Scripts/pmr.exe' if os.name=='nt' else 'bin/pmr')
 wheel=next((root/'dist').glob('*.whl'))
 subprocess.run([str(py),'-m','pip','install','--no-index','--no-deps',str(wheel)],check=True,capture_output=True)
 packages=json.loads(subprocess.run([str(py),'-m','pip','list','--format=json','--disable-pip-version-check'],check=True,capture_output=True,text=True).stdout)
 report['packages']=packages;report['extra_dependencies']=sum(p['name'].lower() not in ('pip','setuptools','prompt-model-router') for p in packages)
 environment={**os.environ,'PYTHONPATH':str(root/'tests/offline')}
 commands=[['--version'],['effort','新增單元測試','--supported','low,medium,high','--json'],['classify','Write a short welcome email.','--json'],['hook','--test','Write a short welcome email.','--model','claude-sonnet-5-5'],['models','list','--json'],['models','resolve','gemini-2.5-pro','--explain'],['eval','--golden',str(root/'tests/golden'),'--report',str(root/'out/eval.json'),'--stats','--fail-under','exact=0.85,within1=0.98,floor_recall=1.0,colloquial_fp=0,hook_silence=1.0'],['eval','--golden',str(root/'tests/appendix_a.json'),'--report',str(root/'out/appendix.json'),'--fail-under','exact=1.0,hook_silence=1.0,floor_recall=1.0']]
 report['commands']=[]
 for arguments in commands:
  completed=subprocess.run([str(cli),*arguments],cwd=d,env=environment,capture_output=True,text=True)
  public_args=[a.replace(str(root)+os.sep,'') for a in arguments]
  report['commands'].append({'args':public_args,'exit_code':completed.returncode,'stderr':completed.stderr})
  if completed.returncode:print(arguments,completed.stderr,completed.stdout);raise SystemExit(1)
 wrong=subprocess.run([str(cli),'bad-command'],capture_output=True,text=True,cwd=d,env=environment);report['invalid_argument_exit']=wrong.returncode
 a=subprocess.run([str(cli),'classify','Write a short welcome email.','--json'],capture_output=True,text=True,cwd=d,env=environment,check=True)
 b=subprocess.run([str(py),'-m','prompt_model_router','classify','Write a short welcome email.','--json'],capture_output=True,text=True,cwd=d,env=environment,check=True)
 report['module_equivalent']=a.stdout==b.stdout
 z=subprocess.run([str(py),str(root/'dist/pmr.pyz'),'classify','Write a short welcome email.','--json'],capture_output=True,text=True,cwd=d,env=environment,check=True)
 report['zipapp_equivalent']=json.loads(z.stdout)==json.loads(a.stdout)
 parity_code = '''import json, pathlib, subprocess, sys
from prompt_model_router import evaluate
cases=[json.loads(line) for path in sorted(pathlib.Path(sys.argv[2]).glob('*.jsonl')) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
mismatches=[]
for case in cases:
    actual=subprocess.run([sys.argv[1],'classify',case['prompt'],'--json'],capture_output=True,text=True,check=True)
    if json.dumps(evaluate(case['prompt']).to_dict(),sort_keys=True)!=json.dumps(json.loads(actual.stdout),sort_keys=True): mismatches.append(case['id'])
print(json.dumps({'cases':len(cases),'mismatches':mismatches}))
'''
 parity=subprocess.run([str(py),'-c',parity_code,str(cli),str(root/'tests/golden')],cwd=d,env=environment,capture_output=True,text=True,check=True)
 report['installed_sdk_cli_parity']=json.loads(parity.stdout)
 report['wheel_bytes']=wheel.stat().st_size
 report['source']='synthetic';report['python']=subprocess.run([str(py),'--version'],capture_output=True,text=True).stdout.strip()
 report['passed']=report['extra_dependencies']==0 and report['module_equivalent'] and report['zipapp_equivalent'] and report['invalid_argument_exit']==2 and not report['installed_sdk_cli_parity']['mismatches']
 (root/'out/package-install.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps(report,ensure_ascii=False))
