"""Bounded JSON operations on supplied data, with complete state traces.

No filesystem, network, expression evaluation or persistent state. The caller
must translate the user's rules; these operations do not interpret prose.
"""
import copy
import json
import math


def bounded(value):
    if len(json.dumps(value,allow_nan=False))>16000:
        raise ValueError('State/trace exceeds 16000 characters')
    return value


def fields(value,allowed,required=()):
    if not isinstance(value,dict) or set(value)-set(allowed) or set(required)-set(value):
        raise ValueError('Expected fields '+', '.join(allowed)+'; required '+', '.join(required))


def integer(value):
    if type(value) is not int or abs(value)>1000:raise ValueError('Expected integer between -1000 and 1000')
    return value


def numeric(value):
    if type(value) not in (int,float) or not math.isfinite(value):raise ValueError('Expected finite number')
    return value


def transform(state,operation):
    if not isinstance(operation,dict):raise ValueError('Operation must be an object')
    op=operation.get('op')
    parameters={'reverse':(), 'rotate_left':('count',), 'substitute':('mapping',),
                'decode':('mapping','separator'), 'duplicate':(), 'swap':(),
                'increment':('amount',), 'add_top':(), 'pop':(), 'push':('value',)}
    if op not in parameters:raise ValueError('Unknown operation: '+str(op))
    fields(operation,('op',)+parameters[op],('op',))
    if op in ('reverse','rotate_left'):
        if not isinstance(state,(list,str)):raise ValueError('Expected a sequence')
        if op=='reverse':return state[::-1]
        count=integer(operation.get('count',1))
        count=count%len(state) if state else 0
        return state[count:]+state[:count]
    if op in ('substitute','decode'):
        mapping=operation.get('mapping')
        if not isinstance(state,str) or not isinstance(mapping,dict) or not mapping:
            raise ValueError('Expected string state and nonempty mapping')
        if not all(isinstance(k,str) and isinstance(v,str) for k,v in mapping.items()):
            raise ValueError('Mapping keys and values must be strings')
        if op=='decode':
            separator=operation.get('separator','-')
            if not isinstance(separator,str) or not separator:raise ValueError('Expected nonempty separator')
            inverse={v:k for k,v in mapping.items()}
            if len(inverse)!=len(mapping):raise ValueError('Ambiguous codebook: repeated encoded token')
            tokens=state.split(separator)
            if any(t not in inverse for t in tokens):raise ValueError('Unknown encoded token')
            return bounded(''.join(inverse[t] for t in tokens))
        if any(len(k)!=1 for k in mapping):raise ValueError('Substitution keys must be single characters')
        if any(c not in mapping for c in state):raise ValueError('Unmapped character')
        return bounded(''.join(mapping[c] for c in state))
    if not isinstance(state,list):raise ValueError('Expected stack array; rightmost is top')
    result=copy.deepcopy(state)
    needed=2 if op in ('swap','add_top') else 0 if op=='push' else 1
    if len(result)<needed:raise ValueError('Stack underflow for '+op)
    if op=='duplicate':result.append(copy.deepcopy(result[-1]))
    elif op=='swap':result[-1],result[-2]=result[-2],result[-1]
    elif op=='increment':result[-1]=numeric(result[-1])+numeric(operation.get('amount'))
    elif op=='add_top':
        right,left=numeric(result.pop()),numeric(result.pop());result.append(left+right)
    elif op=='pop':result.pop()
    elif op=='push':
        if 'value' not in operation:raise ValueError('push requires value')
        result.append(copy.deepcopy(operation['value']))
    return bounded(result)


def run(arguments):
    bounded(arguments)
    action=arguments.get('action')
    if action=='aggregate':
        fields(arguments,('action','records','match','unique_by','sum_field'),('action','records'))
        records=arguments['records']
        match=arguments.get('match',{})
        unique_by=arguments.get('unique_by')
        sum_field=arguments.get('sum_field')
        if not isinstance(records,list) or len(records)>100 or any(not isinstance(row,dict) for row in records):
            raise ValueError('Expected up to 100 record objects')
        if not isinstance(match,dict) or any(key is not None and not isinstance(key,str) for key in (unique_by,sum_field)):
            raise ValueError('Expected match object and optional field name strings')
        seen={};trace=[];total=0
        for index,row in enumerate(records):
            if any(key not in row or row[key]!=value or isinstance(row[key],bool)!=isinstance(value,bool)
                   for key,value in match.items()):continue
            if unique_by is not None:
                key=json.dumps(row[unique_by],sort_keys=True,allow_nan=False)
                if key in seen:
                    if sum_field is not None and seen[key]!=row[sum_field]:
                        raise ValueError('Duplicate identifier has conflicting values')
                    continue
                seen[key]=row[sum_field] if sum_field is not None else None
            total+=numeric(row[sum_field]) if sum_field is not None else 1
            trace.append(index)
        return {'result':numeric(total),'trace':trace}
    if action=='sequence':
        fields(arguments,('action','state','steps','operations','program'),('action','state'))
        state=copy.deepcopy(arguments['state'])
        if 'program' in arguments:
            if 'steps' in arguments:raise ValueError('Use steps or program, not both')
            program=arguments['program'];operations=arguments.get('operations')
            if not isinstance(program,list) or len(program)>40 or not isinstance(operations,dict):
                raise ValueError('Expected program array (at most 40) and operations object')
            if any(not isinstance(s,str) or s not in operations for s in program):raise ValueError('Unknown program symbol')
            steps=[operations[s] for s in program]
        else:
            if 'operations' in arguments:raise ValueError('operations requires program')
            steps=arguments.get('steps')
            if not isinstance(steps,list) or len(steps)>40:raise ValueError('Expected at most 40 operation steps')
        trace=[copy.deepcopy(state)]
        for step in steps:
            state=transform(state,step);trace.append(copy.deepcopy(state));bounded(trace)
        return {'result':state,'trace':trace}
    if action=='transition':
        fields(arguments,('action','state','events','transitions','terminal','max_steps','on_limit'),
               ('action','state','events','transitions','terminal'))
        state=arguments['state'];events=arguments['events'];table=arguments['transitions'];terminal=arguments['terminal']
        limit=integer(arguments.get('max_steps',40))
        if not 1<=limit<=40:raise ValueError('max_steps must be 1..40')
        if (not isinstance(state,str) or not isinstance(events,list) or len(events)>40 or
                not isinstance(table,dict) or not isinstance(terminal,list) or
                not all(isinstance(s,str) for s in terminal) or
                not all(isinstance(e,str) for e in events)):
            raise ValueError('Expected string state/events, transitions object and terminal string array')
        if 'on_limit' in arguments and not isinstance(arguments['on_limit'],str):raise ValueError('on_limit must be a state string')
        trace=[state];count=0
        for event in events:
            if state in terminal or count>=limit:break
            row=table.get(state)
            if not isinstance(row,dict) or event not in row or not isinstance(row[event],str):
                raise ValueError('No transition for state '+state+' and event '+event)
            state=row[event];count+=1;trace.append(state);bounded(trace)
        if count==limit and state not in terminal and 'on_limit' in arguments:
            state=arguments['on_limit'];trace.append(state);bounded(trace)
        return {'result':{'state':state,'steps':count},'trace':trace}
    raise ValueError('Typed action must be sequence, transition, or aggregate')
