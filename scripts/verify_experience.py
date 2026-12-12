"""Promote a proposed lesson only after an actual unittest script succeeds.

python -B scripts/verify_experience.py EXPERIENCE_ID --test path/to/test_example.py
The supplied test script runs with normal Python permissions; choose the test
that exercises the recorded failure and fix. Test success has that limited scope.
"""
import argparse
import hashlib
import pathlib
import re
import subprocess
import sys

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from helpers.experience_memory import default_store

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('experience_id');parser.add_argument('--test',required=True,type=pathlib.Path)
    parser.add_argument('--timeout',type=int,default=120)
    args=parser.parse_args()
    path=args.test.resolve(strict=True)
    if path.suffix!='.py':parser.error('Expected a Python unittest script')
    store=default_store();record=store.get(args.experience_id)
    if not record:parser.error('Unknown experience id')
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    result=subprocess.run([sys.executable,'-B',str(path),'-q'],capture_output=True,text=True,
                          timeout=args.timeout,cwd=path.parent)
    transcript=result.stdout+'\n'+result.stderr
    ran=re.search(r'Ran (\d+) tests?',transcript)
    if result.returncode or not ran or int(ran[1])<1 or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
        print('Verification not updated: tests failed, no results were reported, or test source changed.')
        print(transcript[-3000:]);return 1
    evidence=f'{ran[1]} unittest checks passed; test={path.name}; SHA256={digest}; process exit=0.'
    store.record(record['problem'],record['solution'],record['tags'],source='local unittest validation',
                 evidence=evidence,verified=True)
    print('Verified within cited test scope:',record['id']);print(evidence)
    return 0

if __name__=='__main__':raise SystemExit(main())
