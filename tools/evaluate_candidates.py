"""AlphaCode/AlphaEvolve-inspired bounded candidate evaluation."""
import json
from helpers.candidate_search import evaluate,history
name='evaluate_candidates'
description='For explicitly requested alternatives or deeper coding, evaluate up to three complete standalone Python module candidates against existing named unittest checks. Reject syntax errors and AST duplicates first, optionally run smoke tests before full tests. Preserve originals. Return saved candidates and actual test results; nothing is applied automatically. Not a security sandbox or a universal correctness proof.'
arguments='''action: evaluate (default) or history to retrieve matching tested candidates.
path: Existing standalone Python implementation inside V6.
test_file: Existing named unittest file directly importing that module.
candidates: JSON array of one to three complete source strings.
smoke_file: Optional existing quick unittest file; run before test_file.
timeout: Per-check seconds, capped at 10; total batch budget 30 seconds.'''
def summary(result):
    # Keep one compact result in context; full diagnostics remain in the archive.
    value={k:result[k] for k in ('selected_candidate','originals_unchanged','applied','report_path','scope')}
    value['trials']=[]
    for t in result['trials']:
        trial={k:v for k,v in t.items() if k in ('index','syntax_checked','tests_passed','stage','duplicate_of','candidate_path','error')}
        trial['checks']=[{k:v for k,v in c.items() if k in ('tests_run','tests_passed','syntax_checked','error')} for c in t.get('checks',[])]
        for brief,full in zip(trial['checks'],t.get('checks',[])):
            if not full.get('tests_passed'):brief['output']=full.get('output','')[-600:]
        value['trials'].append(trial)
    while len(json.dumps(value))>3000:
        outputs=[c for t in value['trials'] for c in t['checks'] if len(c.get('output',''))>100]
        if not outputs:break
        for c in outputs:c['output']=c['output'][-max(100,len(c['output'])//2):]
    if result.get('error'):value['error']=result['error']
    return value
def execute(args):
    try:
        action=args.get('action','evaluate')
        if action=='history':return json.dumps(history(args['path'],args['test_file']),ensure_ascii=False)
        if action!='evaluate':raise ValueError('Use action evaluate or history.')
        return json.dumps(summary(evaluate(args['path'],args['test_file'],args['candidates'],args.get('smoke_file'),args.get('timeout',10))),ensure_ascii=False)
    except (KeyError,OSError,ValueError,TypeError,SyntaxError) as exc:return 'Error: '+str(exc)
