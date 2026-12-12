"""Pure structured reasoning over explicitly supplied JSON data."""
import json
import os
from helpers.bounded_reasoning import run
from helpers.typed_reasoning import run as run_typed

name = 'reasoning_check'
description = ('Check Boolean logic, strings, filtered data and multi-step state. Pure bounded expressions; '
               'no files, memory, network or Python execution. Translate the user rules, inspect the result/trace. '
               'Use calculate for exact decimal arithmetic. Never save task-local rules to memory.')
arguments = '''action: Prefer sequence for stack/string operations, transition for event protocols.
state: Initial stack array (rightmost top), string, or transition state name.
steps: Array of {"op":...} objects for sequence. Supported ops: duplicate, swap,
increment (amount required), add_top, pop, push (value required), reverse,
rotate_left (count default 1), substitute (mapping: simultaneous character map),
decode (mapping: original symbol to encoded token, separator default "-").
operations: Optional object mapping invented instruction names to op objects.
program: Array of those names; use operations+program instead of steps.
events: For transition, array of event names.
transitions: For transition, {state_name:{event_name:next_state_name}}.
terminal: Array of stopping states. max_steps (1..40) caps consumed events;
on_limit: Optional fallback state when the cap is reached outside terminal.
Returns result and actual trace. At most 40 steps; no code or prose plans.
Example {"action":"sequence","state":[2,5],"steps":[{"op":"duplicate"},{"op":"increment","amount":4}]}.
expression: Alternatively, legacy Python-like pure expression (not a prose plan).
variables: Object of named JSON inputs.
Supports + - * / // %, comparisons, and/or/not, indexing, conditional expressions,
list comprehensions with one variable; functions sum,len,min,max,all,any,sorted,
reverse,join(separator,items),split(text,separator),unique,enumerate,range,invert(mapping).
Example {"variables":{"xs":[4,7,2]},"expression":"sum([x for x in xs if x > 3])"}.
state: Initial JSON value for state tracking.
steps: Array of update expression strings
using state and step, optional stop_when: expression checked AFTER each update.
items: Alternatively an array of inputs, with update: one expression using state,item,step.
Each update replaces the whole state. Returns result and trace. No attributes, imports,
assignments or general Python. Slice syntax supported. Keep calls concise.'''

if os.environ.get('V6_TYPED_REASONING','').lower() not in ('1','true','yes'):
    from helpers.reasoning_policy import LEGACY_DESCRIPTION, LEGACY_ARGUMENTS
    description, arguments = LEGACY_DESCRIPTION, LEGACY_ARGUMENTS

arguments += ('\nAggregate action: {"action":"aggregate","records":[{"id":"A","amount":4}],'
              '"match":{},"unique_by":"id","sum_field":"amount"}. match filters by exact fields. '
              'Omit unique_by to keep all matches. Omit sum_field to count matching records.')


def execute(args):
    try:
        result=run_typed(args) if 'action' in args else run(args)
        return json.dumps(dict(status='success', **result), ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError, SyntaxError, ArithmeticError, KeyError, IndexError, AttributeError, RecursionError) as exc:
        return json.dumps({'status':'error','message':str(exc)[:400]})
