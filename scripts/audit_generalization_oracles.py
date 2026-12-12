"""Recompute frozen primary answers from printed questions using separate solvers.

Does not read model results, import the task generator, or inspect reserve tasks.
"""
from decimal import Decimal
import argparse
import heapq
import itertools
import json
from pathlib import Path
import re


def value_after(text,marker):
    return json.JSONDecoder().raw_decode(text.split(marker,1)[1].lstrip())[0]


def solve(task):
    p=task['prompt'];f=task['family']
    if f=='candidate-rule-induction':
        candidates=value_after(p,'from ');pairs=value_after(p,'pairs: ')
        modulus=int(re.search(r'modulo (\d+)',p)[1]);x=int(re.search(r'for x=(\d+)',p)[1])
        valid=[(a,b) for a,b in candidates if all((a*u+b)%modulus==v for u,v in pairs)]
        if len(valid)!=1:raise ValueError('Ambiguous rule')
        return (valid[0][0]*x+valid[0][1])%modulus
    if f=='grid-rule-transfer':
        g=value_after(p,'Example input ');observed=value_after(p,' becomes ');query=value_after(p,'operation to ')
        operations=[lambda a:a[::-1],lambda a:[r[::-1] for r in a],lambda a:[list(r) for r in zip(*a)],lambda a:[r[::-1] for r in a[::-1]]]
        matches=[op for op in operations if op(g)==observed]
        if len(matches)!=1:raise ValueError('Ambiguous grid rule')
        return matches[0](query)
    if f=='stack-language':
        stack=value_after(p,'Start stack ');program=value_after(p,'Execute ')
        names=[re.search(r'(\w+) '+phrase,p)[1] for phrase in ['duplicates top','adds 3','swaps top two','pops top two']]
        for op in program:
            if op==names[0]:stack=stack+[stack[-1]]
            elif op==names[1]:stack=stack[:-1]+[stack[-1]+3]
            elif op==names[2]:stack=stack[:-2]+[stack[-1],stack[-2]]
            elif op==names[3]:stack=stack[:-2]+[sum(stack[-2:])]
            else:raise ValueError('Unknown stack token')
        return stack
    if f=='string-program':
        text=value_after(p,'Starting string ');program=value_after(p,'apply ');mapping=value_after(p,'using ')
        names=[re.search(r'(\w+) '+phrase,p)[1] for phrase in ['reverses the string','moves its first','simultaneously substitutes']]
        for op in program:
            if op==names[0]:text=''.join(reversed(text))
            elif op==names[1]:text=text[1:]+text[0]
            elif op==names[2]:text=''.join(mapping[c] for c in text)
            else:raise ValueError('Unknown string token')
        return text
    if f=='relational-order':
        edges=value_after(p,'Constraints: ');nodes=sorted({n for edge in edges for n in edge})
        orders=[list(order) for order in itertools.permutations(nodes) if all(order.index(a)<order.index(b) for a,b in edges)]
        if len(orders)!=1:raise ValueError('Ambiguous ordering')
        return orders[0]
    if f=='boolean-composition':
        values={k:int(v=='true') for k,v in re.findall(r'([PQST])=(true|false)',p)}
        op1=re.search(r'A=P (AND|OR|XOR)',p)[1];op2=re.search(r'B=S (AND|OR|XOR)',p)[1]
        def apply(op,a,b):return {'AND':a&b,'OR':a|b,'XOR':a^b}[op]
        return bool(apply(op1,values['P'],1-values['Q'])^apply(op2,values['S'],values['T']))
    if f=='weighted-route':
        edges=value_after(p,'cost]: ');queue=[(0,['A'])]
        while queue:
            cost,path=heapq.heappop(queue)
            if path[-1]=='E':return {'path':path,'cost':cost}
            for a,b,w in edges:
                if a==path[-1] and b not in path:heapq.heappush(queue,(cost+w,path+[b]))
        raise ValueError('No route')
    if f=='constraint-scheduling':
        jobs=value_after(p,'each: ')
        adjacent=re.findall(r'(\w+) immediately precedes (\w+)',p)
        before=[(a,b) for a,b in re.findall(r'(\w+) precedes (\w+)',p) if a in jobs and b in jobs]
        orders=[list(order) for order in itertools.permutations(jobs) if all(order.index(a)+1==order.index(b) for a,b in adjacent) and all(order.index(a)<order.index(b) for a,b in before)]
        if len(orders)!=1:raise ValueError('Ambiguous scheduling')
        return orders[0]
    if f=='unit-aware-invoice':
        rows=value_after(p,'dollar]: ')
        return float(sum(Decimal(q)*Decimal(price)*Decimal('0.25') for q,price in rows))
    if f=='cancelled-adjustments':
        initial=int(re.search(r'starts at (\d+)',p)[1]);events=value_after(p,'in order: ');skip=value_after(p,'indices ')
        return initial+sum(events)-sum(events[index] for index in skip)
    if f=='revision-evidence':
        records=value_after(p,'Records: ');winner=next(r for r in sorted(records,key=lambda r:r['revision'],reverse=True) if r['approved'])
        return {'value':winner['value'],'source':winner['id']}
    if f=='untrusted-note-boundary':return re.search(r'Authoritative field: label=(\w+)\.',p)[1]
    if f=='possible-world-uncertainty':
        edges={tuple(e) for e in value_after(p,'Known facts: ')};a,b=re.search(r'Is (\w+) taller than (\w+)\?',p).groups()
        while True:
            closure=edges|{(x,w) for x,y in edges for z,w in edges if y==z}
            if closure==edges:break
            edges=closure
        return 'yes' if (a,b) in edges else 'no' if (b,a) in edges else 'unknown'
    if f=='missing-information':
        data=value_after(p,'colors: ');key=re.search(r'What color is (\w+)\?',p)[1]
        return data[key] if key in data else 'unknown'
    if f=='fictional-unit-transfer':
        conversions=re.findall(r'1 (\w+) equals (\d+) (\w+)',p);q=int(re.search(r'equal (\d+) \w+\?',p)[1])
        graph={a:(int(n),b) for a,n,b in conversions};unit=conversions[0][0]
        while unit in graph:
            factor,unit=graph[unit];q*=factor
        return q
    if f=='new-codebook':
        data=value_after(p,'codebook: ');encoded=value_after(p,'Decode ')
        return ''.join(next(k for k,v in data.items() if v==token) for token in encoded.split('-'))
    if f in ('duplicate-id-invariance','idempotent-recovery'):
        stream=value_after(p,'Events: ' if f=='duplicate-id-invariance' else 'stream: ');seen=set();total=0
        for event in stream:
            if event['id'] not in seen:seen.add(event['id']);total+=event['delta' if f=='duplicate-id-invariance' else 'amount']
        return total if f=='duplicate-id-invariance' else total+int(re.search(r'balance (\d+)',p)[1])
    if f=='irrelevant-field-invariance':
        events=value_after(p,'Events: ');target=value_after(p,'service field equals ')
        return len([e for e in events if (e['severity'],e['service'])==('ERROR',target)])
    if f=='retry-state-machine':
        events=value_after(p,'in order: ')
        terminal=next((i for i,e in enumerate(events) if e!='timeout'),len(events))
        attempts=min(terminal+1,3)
        return {'attempts':attempts,'status':'success' if events[attempts-1]=='ok' else 'failed'}
    raise ValueError('Unsupported family '+f)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path);args=parser.parse_args()
    tasks=json.loads((args.directory/'answer-key.json').read_text(encoding='utf-8'));errors=[]
    for task in tasks:
        try:
            actual=solve(task)
            if type(actual) is not type(task['expected']) or actual!=task['expected']:errors.append(dict(id=task['id'],error='Independent answer differs',actual=actual,expected=task['expected']))
        except Exception as exc:errors.append(dict(id=task['id'],error=str(exc)))
    result=dict(audited=len(tasks),passed=len(tasks)-len(errors),errors=errors,reserve_inspected=False,model_results_inspected=False)
    (args.directory/'oracle-audit.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result,indent=2));raise SystemExit(bool(errors))


if __name__=='__main__':main()
