"""Recognize explicit record operations without guessing fields or intent."""
import json
import re
from helpers.response_contract import _unique_object

FIELD = r'[A-Za-z_][\w-]*'
FORMAT = r'\s*(?:Return (?:only )?(?:the count as |the result as )?a JSON number\.)?'


def parse_aggregate(prompt):
    start = prompt.find('[')
    if start < 0:
        return None
    try:
        records, end = json.JSONDecoder(object_pairs_hook=_unique_object).raw_decode(prompt[start:])
    except (ValueError, RecursionError):
        return None
    if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
        return None
    prefix, suffix = prompt[:start].strip(), prompt[start+end:].strip()
    args = dict(action='aggregate', records=records)
    initial = 0

    if re.fullmatch(r'(?:An import repeats events\. Identical ids represent the same event and count once, even if repeated\. )?(?:Events|Records):', prefix, re.I):
        condition = rf'({FIELD})(?: field)? (?:equals|=) ("(?:[^"\\]|\\.)*"|true|false|null|-?\d+(?:\.\d+)?|[A-Za-z_][\w-]*)'
        count = re.fullmatch(rf'\.?\s*Count records (?:whose|where) {condition}(?: and {condition})?\.(?: Ignore message text when classifying\.)?{FORMAT}', suffix, re.I)
        if count:
            filters={}
            for field,value in (count.groups()[:2],count.groups()[2:]):
                if field is None:continue
                if field in filters:return None
                try:filters[field]=json.loads(value)
                except ValueError:
                    if value.startswith('"'):return None
                    filters[field]=value
            return dict(args,match=filters),initial
        distinct=re.fullmatch(rf'\.?\s*Count (?:unique|distinct) ({FIELD})(?: values)?\.{FORMAT}',suffix,re.I)
        if distinct:return dict(args,unique_by=distinct[1]),initial
        match = re.fullmatch(rf'\.?\s*(?:Compute|Find) the sum of ({FIELD}) over unique ({FIELD})(?:s)?\.{FORMAT}', suffix, re.I)
        if not match:
            return None
        field, key = match.groups()
        if records and all(key not in row and key.endswith('s') and key[:-1] in row for row in records):
            key = key[:-1]
        args.update(sum_field=field, unique_by=key)
    elif (match := re.fullmatch(r'An idempotent service starts with balance (-?\d{1,12})\. Each transaction id is applied exactly once; retries with the same id have no additional effect\. Attempt stream:', prefix, re.I)):
        if not re.fullmatch(rf'\.?\s*Compute final balance\.{FORMAT}', suffix, re.I):
            return None
        initial = int(match[1])
        args.update(unique_by='id', sum_field='amount')
    else:
        return None
    return args, initial
