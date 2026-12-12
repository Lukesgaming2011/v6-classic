"""Route explicit, ordered ledger rules to the tested sandbox checker."""
import json
from pathlib import Path
import re

from helpers.aggregate_intent import FIELD
from helpers.response_contract import _unique_object

CHECKER = Path(__file__).with_name('inventory_checker.js')
LIMIT = (1 << 53) - 1
REPEAT_QUESTION = 'Should I count every matching row, or keep only the first match per ID? If I should deduplicate, which field is the ID?'


def inventory_followup(prompt, history):
    if len(history)<2 or [m['role'] for m in history[-2:]]!=['user','assistant']:
        return None
    previous,reply=history[-2:]
    if reply['text']!=REPEAT_QUESTION or reply['status']!='complete':
        return None
    rule=prompt.strip().rstrip('.')
    if re.fullmatch(rf'(?:Count every matching row|Keep (?:only )?the first matching record per {FIELD})',rule,re.I):
        original=previous['text']
        threshold=re.search(r'\bMark completed only if\b',original,re.I)
        if threshold and parse_inventory(original,clarify=True)==REPEAT_QUESTION:
            return parse_inventory(original[:threshold.start()]+rule+'. '+original[threshold.start():])
    return None
RULES = re.compile(
    rf'\.?\s*Sum ({FIELD}) only for rows whose ({FIELD}) (?:is|equals) (["\'])([\w -]+)\3\.\s*'
    rf'(?:(Keep (?:only )?the first matching record per ({FIELD})\.|'
    rf'Count every matching row(?:, even if ({FIELD}) repeats)?\.)\s*)?'
    r'(?:Return (?:a )?JSON (?:object )?with total and completed\.\s*)?'
    r'Mark completed only if (?:the )?(?:confirmed )?total is at least (-?\d{1,16})\.?', re.I,
)


def parse_inventory(prompt, *, clarify=False, default_count_repeats=False):
    start = prompt.find('[')
    if start < 0 or not re.fullmatch(r'[\w -]{0,60}\brecords:\s*', prompt[:start], re.I):
        return None
    try:
        records, end = json.JSONDecoder(object_pairs_hook=_unique_object).raw_decode(prompt[start:])
    except (ValueError, RecursionError):
        return None
    rule = RULES.fullmatch(prompt[start+end:].strip())
    if not rule or not isinstance(records,list) or len(records)>100:
        return None
    amount,status,_,confirmed,repeat_rule,unique,repeats,target=rule.groups()
    target=int(target)
    if abs(target)>LIMIT:return None
    for row in records:
        if not isinstance(row,dict) or not isinstance(row.get(status),str):return None
        if row[status]!=confirmed:continue
        if type(row.get(amount)) is not int:return None
        if unique and (type(row.get(unique)) not in (str,int) or
                       isinstance(row[unique],int) and abs(row[unique])>LIMIT):return None
    if sum(abs(row[amount]) for row in records if row[status]==confirmed)>LIMIT:return None
    if repeat_rule is None and not default_count_repeats:
        if not clarify:return None
        return REPEAT_QUESTION
    return dict(records=records,id_field=unique or repeats,amount_field=amount,status_field=status,
                confirmed_status=confirmed,count_repeats=unique is None,target=target)


async def check_inventory(sandbox,args):
    result=await sandbox.tools.run(CHECKER.read_text(encoding='utf-8'),args)
    value=result.get('result')
    if (result.get('status')!='success' or not isinstance(value,dict) or set(value)!={'total','completed'}
        or type(value['total']) is not int or type(value['completed']) is not bool):
        return None
    return value
