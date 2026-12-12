"""Schema-constrained transport, separating tool requests from final JSON data."""
import json
import re
from decimal import Decimal
from helpers.response_contract import _unique_object


def obj(properties,required):
    return dict(type='object',properties=properties,required=required,additionalProperties=False)


def parse_call(reply, registered):
    """Accept one complete JSON envelope with an exact registered tool name."""
    try:
        value = json.loads(reply, object_pairs_hook=_unique_object,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
    except (ValueError, TypeError):
        return []
    if not isinstance(value, dict) or set(value) != {'tool', 'arguments'}:
        return []
    name, arguments = value['tool'], value['arguments']
    if isinstance(name, str) and name in registered and isinstance(arguments, dict):
        if name == 'calculate' and (set(arguments) != {'expression'} or
                                    not isinstance(arguments['expression'], str) or not arguments['expression'].strip()):
            return []
        return [(name, arguments)]
    return []


def schema(kind,registered):
    branches=[obj({'final':{'type':kind}},['final'])]
    if 'calculate' in registered:
        branches.append(obj({'tool':{'type':'string','enum':['calculate']},
            'arguments':obj({'expression':{'type':'string'}},['expression'])},['tool','arguments']))
    if 'reasoning_check' in registered:
        mapping={'type':'object','additionalProperties':{'type':'string'}}
        operations=[]
        for name,parameters,required in [
            ('duplicate',{},[]),('swap',{},[]),('add_top',{},[]),('pop',{},[]),('reverse',{},[]),
            ('increment',{'amount':{'type':'number'}},['amount']),('push',{'value':{}},['value']),
            ('rotate_left',{'count':{'type':'integer'}},[]),
            ('substitute',{'mapping':mapping},['mapping']),
            ('decode',{'mapping':mapping,'separator':{'type':'string'}},['mapping'])]:
            operations.append(obj(dict(parameters,op={'type':'string','enum':[name]}),['op']+required))
        operation={'oneOf':operations}
        seq={'action':{'type':'string','enum':['sequence']},
             'state':{'anyOf':[{'type':'string'},{'type':'array','items':{}}]}}
        direct=obj(dict(seq,steps={'type':'array','items':operation}),['action','state','steps'])
        named=obj(dict(seq,operations={'type':'object','additionalProperties':operation},
                       program={'type':'array','items':{'type':'string'}}),['action','state','operations','program'])
        transition=obj({'action':{'type':'string','enum':['transition']},'state':{'type':'string'},
            'events':{'type':'array','items':{'type':'string'}},
            'transitions':{'type':'object','additionalProperties':{'type':'object','additionalProperties':{'type':'string'}}},
            'terminal':{'type':'array','items':{'type':'string'}},'max_steps':{'type':'integer'},'on_limit':{'type':'string'}},
            ['action','state','events','transitions','terminal'])
        expression=obj({'expression':{'type':'string'},'variables':{'type':'object','additionalProperties':True}},['expression'])
        aggregate=obj({'action':{'type':'string','enum':['aggregate']},'records':{'type':'array','items':{'type':'object','additionalProperties':True}},
                       'match':{'type':'object','additionalProperties':True},'unique_by':{'type':'string'},'sum_field':{'type':'string'}},['action','records'])
        choices=[expression,direct,named,transition,aggregate] if kind in ('boolean','number','object') else [direct,named,transition,expression]
        if kind=='boolean':choices=[expression]
        branches.append(obj({'tool':{'type':'string','enum':['reasoning_check']},
            'arguments':{'oneOf':choices}},['tool','arguments']))
    other=sorted(set(registered)-{'calculate','reasoning_check'})
    if other:
        branches.append(obj({'tool':{'type':'string','enum':other},'arguments':{'type':'object','additionalProperties':True}},['tool','arguments']))
    return {'oneOf':branches}


def final_value(reply):
    """Return exact final JSON text and provenance; never interpret final as a tool."""
    match=re.match(r'^\s*\{\s*"final"\s*:\s*',reply)
    if not match:return reply,False
    try:
        decoder=json.JSONDecoder(parse_float=Decimal,object_pairs_hook=_unique_object,
            parse_constant=lambda _:(_ for _ in ()).throw(ValueError('Nonfinite JSON')))
        _,end=decoder.raw_decode(reply,match.end())
        if reply[end:].strip()!='}':return reply,False
        return reply[match.end():end],True
    except (ValueError,TypeError):return reply,False
