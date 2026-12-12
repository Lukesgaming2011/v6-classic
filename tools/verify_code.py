"""Verify written code without confusing syntax with behavioral correctness."""
import json
from helpers.code_verification import verify
name='verify_code'
description='Check Python syntax; optionally run an explicitly named unittest file. Report the actual result and test count. Syntax alone does not prove correctness. Only claim behavior tested when real tests ran and passed; this does not automatically certify experience memory.'
arguments='''path: Python file inside V6.
test_file: Optional explicit unittest Python file inside V6.
timeout: Optional seconds, max 120.'''
def execute(args):
    try:return json.dumps(verify(args['path'],args.get('test_file'),int(args.get('timeout',30))),ensure_ascii=False)
    except (KeyError,OSError,ValueError,TypeError) as exc:return 'Error: '+str(exc)
