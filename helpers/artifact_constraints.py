"""Conservative deterministic checks for explicit data-artifact requirements.

No generated code, filesystem access, benchmark imports, or hidden expected
answers. All numeric evidence is read through the caller's authorized runner.
Only supported, unambiguous constraints are checked; this is not a general
natural-language specification verifier.
"""
import csv
from decimal import Decimal, InvalidOperation, localcontext
import io
import json
import re

from helpers.tool_outcomes import tool_result_is_error

MAX_SOURCE_CHARS = 200000
MAX_PAGES = 32
MAX_ROWS = 5000


class ConstraintUnavailable(ValueError):
    pass


def _strings_or_numbers(values):
    return (all(isinstance(v, str) for v in values) or
            all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values))


def _arrays(value, path=()):
    if isinstance(value, list):
        yield path, value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from _arrays(child, path+(key,))


def _read_csv(path, runner):
    """Read complete paginated evidence; never grade a partial table as complete."""
    pieces, offset, seen, size = [], 0, set(), 0
    for _ in range(MAX_PAGES):
        try:
            result = runner('file_management', {'action': 'read', 'path': path, 'offset': offset,
                                               'limit': 100, 'include_metadata': True})
        except Exception as exc:
            raise ConstraintUnavailable(f'CSV reader raised {type(exc).__name__}; the sum remains unverified.') from exc
        if tool_result_is_error(result):
            raise ConstraintUnavailable(f'Cannot read CSV evidence {path!r}.')
        try:
            data = json.loads(result) if isinstance(result, str) else result
        except (ValueError, TypeError):
            data = None
        if isinstance(data, dict) and isinstance(data.get('content'), str) and ('path' in data or 'total_lines' in data):
            content = data['content']
            following = data.get('next_offset')
        else:
            content, following = str(result), None
            if '[WARNING: File truncated.' in content:
                raise ConstraintUnavailable('CSV source is truncated; a complete source is required.')
        size += len(content)
        if size > MAX_SOURCE_CHARS:
            raise ConstraintUnavailable('CSV evidence exceeds the bounded validation allowance.')
        fingerprint = (offset, content)
        if fingerprint in seen:
            raise ConstraintUnavailable('CSV pagination repeated a page.')
        seen.add(fingerprint)
        pieces.append(content)
        if following is None:
            break
        if not isinstance(following, int) or following <= offset:
            raise ConstraintUnavailable('CSV pagination did not advance.')
        offset = following
    else:
        raise ConstraintUnavailable('CSV pagination exceeded the validation allowance.')
    reader = csv.DictReader(io.StringIO(''.join(pieces).removeprefix('\ufeff'), newline=''))
    fields = reader.fieldnames or []
    rows = []
    for row in reader:
        if len(rows) >= MAX_ROWS:
            raise ConstraintUnavailable('CSV evidence exceeds the row allowance.')
        rows.append(row)
    return fields, rows


class ArtifactConstraints:
    @property
    def active(self):
        return bool(self.sort_requested or self.sums or self.products or self.grouped_product)

    def __init__(self, query=''):
        self.query = query or ''
        text = self.query.replace('`', '')
        positive_sorts = []
        for match in re.finditer(r'\bsort(?:ed)?\b(?!\.[A-Za-z0-9])', text, re.I):
            prefix = text[max(0, match.start()-60):match.start()]
            if not re.search(r"(?:do\s+not|don't|never|avoid|without|not)\s+(?:\w+\s+){0,2}$", prefix, re.I):
                positive_sorts.append(match)
        self.sort_requested = bool(positive_sorts)
        scope = re.split(r'[;.\n]|\bbut\b', text[positive_sorts[0].start():], maxsplit=1, flags=re.I)[0] if positive_sorts else ''
        by = re.search(r'\bsorted\s+(?:alphabetically\s+)?by\s+[\"\']?([A-Za-z_][\w-]*)', scope, re.I)
        self.sort_key = by.group(1) if by else None
        named = re.search(r'\bsort\s+[\"\']?([A-Za-z_][\w-]*)[\"\']?\s+(?:alphabetically|ascending|descending)\b', scope, re.I)
        self.sort_array = named.group(1) if named else None
        self.reverse = bool(re.search(r'\bdescending\b|\breverse alphabetical', scope, re.I))
        # Compile only an explicit mapping, e.g. "net_total (sum of amount)".
        sums = re.findall(r'\b([A-Za-z_][\w-]*)\s*\(\s*(?:the\s+)?sum\s+of\s+[\"\']?([A-Za-z_][\w-]*)[\"\']?\s*\)', text, re.I)
        self.sums = list(dict.fromkeys(sums))
        self.products = re.findall(r'\b([A-Za-z_][\w-]*)\s*\(\s*(?:the\s+)?sum\s+of\s+([A-Za-z_][\w-]*)\s+times\s+([A-Za-z_][\w-]*)\s*\)', text, re.I)
        factors = re.search(r'\beach\s+(?:line|row)\s+as\s+([A-Za-z_][\w-]*)\s+times\s+([A-Za-z_][\w-]*)', text, re.I)
        output = re.search(r'\bwith\s+(?:(?:an?|the|integer|numeric)\s+)*([A-Za-z_][\w-]*)', text, re.I)
        if factors and output and 'total' in output.group(1).lower():
            self.products.append((output.group(1), factors.group(1), factors.group(2)))
        self.products = list(dict.fromkeys(self.products))
        grouped = re.search(r'\bobject\s+mapping\s+(?:each\s+)?([A-Za-z_][\w-]*)\s+to\s+(?:its\s+)?total\s+[A-Za-z_][\w-]*\s*[,;:]\s*([A-Za-z_][\w-]*)\s+times\s+([A-Za-z_][\w-]*)', text, re.I)
        self.grouped_product = grouped.groups() if grouped else None
        artifact = re.search(r'\bsave\s+([\w./\\-]+\.json)\s+as\s+an?\s+object\s+mapping\b',text,re.I)
        self.grouped_artifact = artifact.group(1) if artifact else None

    def validate(self, content, csv_paths=(), runner=None, artifact_path=None):
        if not self.active:
            return []
        try:
            value = json.loads(content)
        except (ValueError, TypeError):
            return []  # File-format checking owns malformed JSON.
        errors = []
        if self.grouped_product and isinstance(value,dict):
            import ntpath
            in_scope = not self.grouped_artifact or artifact_path is None or ntpath.normcase(ntpath.normpath(str(artifact_path))) == ntpath.normcase(ntpath.normpath(self.grouped_artifact))
            if in_scope:
                try:
                    group,left,right=self.grouped_product
                    tables=[]
                    for path in sorted(csv_paths):
                        fields,rows=_read_csv(path,runner)
                        if all(c in fields for c in (group,left,right)):tables.append((path,rows))
                    if len(tables)!=1:raise ConstraintUnavailable('Grouped total requires one unambiguous observed CSV source.')
                    amounts={}
                    for row in tables[0][1]:
                        factors=[Decimal(str(row[c]).strip()) for c in (left,right)]
                        if any(not f.is_finite() or abs(f.as_tuple().exponent)>1000 or len(f.as_tuple().digits)>1000 for f in factors):
                            raise ConstraintUnavailable('Grouped total numeric range exceeded.')
                        with localcontext() as context:
                            context.prec=max(50,sum(len(f.as_tuple().digits) for f in factors)+8)
                            amounts.setdefault(row[group],[]).append(factors[0]*factors[1])
                    expected={}
                    for key,terms in amounts.items():
                        with localcontext() as context:
                            context.prec=max(50,max(t.adjusted() for t in terms)-min(t.as_tuple().exponent for t in terms)+8)
                            expected[key]=sum(terms,Decimal(0))
                    if set(value)!=set(expected) or any(type(value[k]) not in (int,float) or Decimal(str(value[k]))!=total for k,total in expected.items() if k in value):
                        errors.append('Grouped arithmetic verification failed. Expected totals from observed CSV evidence: '+json.dumps({k:str(v) for k,v in expected.items()})+'. Repair the saved artifact with tools.')
                except (ConstraintUnavailable,InvalidOperation,TypeError,ValueError,KeyError,csv.Error) as exc:
                    errors.append('Grouped sum verification unavailable: '+str(exc))
        if self.sort_requested:
            candidates = list(_arrays(value))
            if self.sort_array:
                candidates = [(p, a) for p, a in candidates if p and p[-1] == self.sort_array]
            elif isinstance(value, list):
                candidates = [((), value)]
            if self.sort_key:
                candidates = [(p, a) for p, a in candidates
                              if all(isinstance(item, dict) and self.sort_key in item for item in a)]
            else:
                candidates = [(p, a) for p, a in candidates if _strings_or_numbers(a)]
            # An unrelated metadata artifact may not contain the requested array.
            # Multiple eligible arrays are ambiguous, so never choose one by guess.
            if len(candidates) == 1:
                path, array = candidates[0]
                keys = [item[self.sort_key] for item in array] if self.sort_key else array
                if len(keys) > MAX_ROWS:
                    errors.append('Sort validation exceeds the bounded row allowance.')
                elif _strings_or_numbers(keys):
                    expected = sorted(keys, reverse=self.reverse)
                    if keys != expected:
                        label = '.'.join(path) or 'root array'
                        errors.append('Sort constraint failed for ' + label +
                                      (f' by {self.sort_key!r}' if self.sort_key else '') +
                                      '. Required ' + ('descending' if self.reverse else 'ascending') +
                                      ' order. Correct key order from the saved data: ' + json.dumps(expected, ensure_ascii=False) +
                                      '. Repair the artifact with tools; do not merely describe the sorted order.')
        numeric = [(label, [column]) for label, column in self.sums]
        numeric.extend((label, [left, right]) for label, left, right in self.products)
        if numeric and isinstance(value, dict):
            for output_field, columns in numeric:
                if output_field not in value:
                    continue  # Another deliverable may be unrelated to this check.
                if not runner or not csv_paths:
                    errors.append(f'Cannot verify {output_field!r}: no observed CSV source is available.')
                    continue
                try:
                    tables = []
                    for path in sorted(csv_paths):
                        fields, rows = _read_csv(path, runner)
                        if all(column in fields for column in columns):
                            tables.append((path, rows))
                    if len(tables) != 1:
                        raise ConstraintUnavailable(f'Expected one unambiguous CSV source with columns {columns!r}; found {len(tables)}.')
                    path, rows = tables[0]
                    amounts = []
                    for row in rows:
                        factors = [Decimal(str(row[column]).strip()) for column in columns]
                        for factor in factors:
                            if not factor.is_finite():
                                raise ConstraintUnavailable('Non-finite CSV values cannot be verified as an ordinary sum.')
                            if abs(factor.as_tuple().exponent) > 1000 or len(factor.as_tuple().digits) > 1000:
                                raise ConstraintUnavailable('Numeric magnitude exceeds the bounded validation allowance.')
                        with localcontext() as context:
                            context.prec = max(50, sum(len(f.as_tuple().digits) for f in factors)+8)
                            amount = Decimal(1)
                            for factor in factors:
                                amount *= factor
                        amounts.append(amount)
                    with localcontext() as context:
                        context.prec = max(50, max((a.adjusted() for a in amounts), default=0) -
                                           min((a.as_tuple().exponent for a in amounts), default=0) + 8)
                        total = sum(amounts, Decimal(0))
                    actual = value[output_field]
                    if isinstance(actual, bool) or not isinstance(actual, (int, float)) or Decimal(str(actual)) != total:
                        expression = ' times '.join(repr(column) for column in columns)
                        errors.append(f'Numeric constraint failed: {output_field!r} must equal the sum of {expression} '
                                      f'across {len(rows)} rows in {path!r}. Deterministic sum: {total}; saved value: {actual!r}. '
                                      'Repair the saved artifact with tools.')
                except (ConstraintUnavailable, InvalidOperation, TypeError, ValueError, KeyError, csv.Error) as exc:
                    errors.append('Sum verification unavailable: ' + str(exc))
        return errors
