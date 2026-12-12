"""Request-derived final JSON contracts and bounded, explicit arithmetic checks.

No eval/exec, model-generated expressions, hidden answers, or natural-language
word-problem guessing. Unsupported requests retain ordinary model behavior.
"""
import ast
from decimal import Decimal, InvalidOperation, Inexact, localcontext
import json
import re


def _unique_object(pairs):
    value={}
    for key,item in pairs:
        if key in value:raise ValueError('Duplicate JSON key')
        value[key]=item
    return value


def calculate(expression):
    if len(expression)>300: raise ValueError('Expression too long')
    tree=ast.parse(expression,mode='eval')
    if sum(1 for _ in ast.walk(tree))>100: raise ValueError('Expression too complex')
    def visit(node):
        if isinstance(node,ast.Constant) and type(node.value) in (int,float):
            value=Decimal(ast.get_source_segment(expression,node))
            if not value.is_finite() or abs(value.adjusted())>100: raise ValueError('Numeric range exceeded')
            return value
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
            value=visit(node.operand)
            return -value if isinstance(node.op,ast.USub) else value
        if isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Add,ast.Sub,ast.Mult,ast.Div)):
            left,right=visit(node.left),visit(node.right)
            if isinstance(node.op,ast.Add):return left+right
            if isinstance(node.op,ast.Sub):return left-right
            if isinstance(node.op,ast.Mult):return left*right
            return left/right
        raise ValueError('Only numeric +, -, *, / and parentheses are supported')
    with localcontext() as context:
        context.prec=100
        context.traps[Inexact]=True
        value=visit(tree.body)
    if not value.is_finite() or abs(value.adjusted())>200: raise ValueError('Numeric range exceeded')
    return value


class ResponseContract:
    def __init__(self,query=''):
        self.kind=None
        self.expected_number=None
        self.expected_time=None
        # "Save a JSON array" describes a file, not the final chat reply.
        matches=list(re.finditer(r'\b(?:return|answer(?:\s+with)?)\s+(?:only\s+)?(?:the\s+)?(?:a\s+|an\s+)?(?:reduced fraction as a\s+)?JSON\s+(number|string|array|object|boolean|true\s+or\s+false)\b',query,re.I))
        if matches:self.kind=matches[-1].group(1).lower()
        if not self.kind:
            described=list(re.finditer(r'\b(?:return|answer|list)\b[^.;\n]{0,120}?\bJSON\s+(number|string|array|object|boolean|true\s+or\s+false)\b',query,re.I))
            described=[m for m in described if not re.search(r'\b(?:save|write|create)\b',m.group(0),re.I)]
            if described:self.kind=described[-1].group(1).lower()
        if self.kind=='true or false':self.kind='boolean'
        if not self.kind and not re.search(r'\b(?:save|write|create)\b',query,re.I) and re.search(r'\bJSON array only\b',query,re.I):self.kind='array'
        arithmetic=re.search(r'^\s*(?:compute|calculate)\s+(.+?)\s+exactly\s*\.\s*(?:return|answer)\b',query,re.I|re.S)
        if arithmetic:
            expression=arithmetic.group(1).lower()
            for word,operator in [('multiplied by','*'),('divided by','/'),('times','*'),('plus','+'),('minus','-')]:
                expression=re.sub(r'\b'+word+r'\b',operator,expression)
            if re.fullmatch(r'[\d\s.+*/()\-]+',expression):
                try:self.expected_number=calculate(expression)
                except (ValueError,SyntaxError,InvalidOperation,ArithmeticError):pass
        # Only an explicit, unambiguous 24-hour start plus minute duration.
        # Multiple times/durations, conditional schedules and AM/PM are unsupported.
        starts=list(re.finditer(r'\bstarts?\s+at\s+(\d{1,2}):(\d{2})\b',query,re.I))
        durations=list(re.finditer(r'\b(\d+)\s*[- ]\s*minutes?\b',query,re.I))
        if (self.kind=='string' and len(starts)==len(durations)==1 and
                len(re.findall(r'\b\d{1,2}:\d{2}\b',query))==1 and
                re.search(r'\b(?:ending|end|finishing|finish)\b',query,re.I) and
                not re.search(r'\b(?:if|not|AM|PM)\b',query,re.I)):
            hour,minute=map(int,starts[0].groups())
            duration=int(durations[0].group(1))
            if 0<=hour<24 and 0<=minute<60 and 0<=duration<=10080:
                end=(hour*60+minute+duration)%1440
                self.expected_time=f'{end//60:02d}:{end%60:02d}'

    def directive(self):
        if not self.kind:return ''
        return ('Final response contract: return exactly one JSON '+self.kind+
                ' value. No wrapper object unless object was requested; no markdown or explanation. '
                'Tool requests still use the normal tool protocol. This applies only to your final answer.')

    def normalize(self,reply):
        if not self.kind:return reply
        text=reply.strip()
        fence=re.fullmatch(r'```(?:json)?\s*\n([\s\S]*?)\n```',text,re.I)
        if fence:text=fence.group(1).strip()
        try:
            value=json.loads(text,parse_float=Decimal,object_pairs_hook=_unique_object,parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Non-finite JSON')))
        except (ValueError,TypeError):return reply
        if self.kind in ('number','string','boolean') and isinstance(value,dict) and len(value)==1:
            value=next(iter(value.values()))
        if self.kind=='number' and isinstance(value,Decimal):return str(value) if value.is_finite() else reply
        if self.kind in ('object','array'):return text
        try:return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':'))
        except (ValueError,TypeError):return reply

    def error(self,reply):
        if not self.kind:return ''
        try:value=json.loads(reply,object_pairs_hook=_unique_object,parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Non-finite JSON')))
        except (ValueError,TypeError):return 'Final answer is not one valid JSON value. '+self.directive()
        valid={'number':type(value) in (int,float),'string':isinstance(value,str),
               'boolean':type(value) is bool,'array':isinstance(value,list),'object':isinstance(value,dict)}[self.kind]
        if not valid:return 'Final JSON type mismatch. '+self.directive()
        if self.kind=='number' and not Decimal(str(value)).is_finite():return 'Final JSON number must be finite.'
        if self.kind=='number' and self.expected_number is not None and Decimal(reply)!=self.expected_number:
            return f'Arithmetic verification failed. The explicit numeric expression evaluates to {self.expected_number}. Recompute and return the verified JSON number.'
        if self.kind=='string' and self.expected_time is not None and value!=self.expected_time:
            return f'Clock arithmetic verification failed. Adding the explicit minute duration to the stated 24-hour start gives {self.expected_time}. Return that verified time as a JSON string.'
        return ''
