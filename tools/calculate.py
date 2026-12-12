"""Pure, bounded decimal arithmetic. No filesystem, shell, network, or eval."""
import json
from helpers.response_contract import calculate

name='calculate'
description='Compute numeric arithmetic exactly using decimal +, -, *, / and parentheses. Translate source quantities and units carefully; the calculator verifies arithmetic, not interpretation.'
arguments='expression: Numeric expression, for example (12 * 0.25) + (3 * 1.10).'


def execute(args):
    expression=args.get('expression','')
    if not isinstance(expression,str):return json.dumps({'status':'error','message':'expression must be a string'})
    try:return json.dumps({'status':'success','expression':expression,'result':str(calculate(expression))})
    except (ValueError,SyntaxError,ArithmeticError) as exc:
        return json.dumps({'status':'error','message':str(exc)})
