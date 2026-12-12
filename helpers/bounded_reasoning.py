"""Small pure expression interpreter. No Python eval, imports or host access.

Expressions operate on supplied JSON values only. Each intermediate value and
operation count is bounded, including comprehension expansion and state traces.
"""
import ast
import json
import operator


class Interpreter:
    def __init__(self):
        self.remaining = 10000

    def check(self, value):
        if len(json.dumps(value, allow_nan=False)) > 16000:
            raise ValueError('Intermediate value exceeds 16000 characters')
        return value

    def expression(self, source, variables):
        if not isinstance(source, str) or len(source) > 3000:
            raise ValueError('Expression must be a string of at most 3000 characters')
        tree = ast.parse(source.strip(), mode='eval')
        if sum(1 for _ in ast.walk(tree)) > 600:
            raise ValueError('Expression too complex')
        if isinstance(tree.body, ast.Constant) and isinstance(tree.body.value,str):
            raise ValueError('Supply an executable transformation, not a quoted description of a plan')
        return self.visit(tree.body, variables)

    def visit(self, node, env):
        self.remaining -= 1
        if self.remaining < 0:
            raise ValueError('Operation budget exceeded')
        value = self._visit(node, env)
        return self.check(value)

    def _visit(self, n, env):
        go = lambda x: self.visit(x, env)
        if isinstance(n, ast.Constant) and type(n.value) in (str, int, float, bool, type(None)):
            return n.value
        if isinstance(n, ast.Name) and n.id in env:
            return env[n.id]
        if isinstance(n, (ast.List, ast.Tuple)):
            return [go(x) for x in n.elts]
        if isinstance(n, ast.Dict):
            if any(k is None for k in n.keys): raise ValueError('No dictionary expansion')
            return {go(k): go(v) for k, v in zip(n.keys, n.values)}
        if isinstance(n, ast.Subscript):
            if isinstance(n.slice, ast.Slice):
                s = n.slice
                return go(n.value)[slice(go(s.lower) if s.lower else None,
                                        go(s.upper) if s.upper else None,
                                        go(s.step) if s.step else None)]
            return go(n.value)[go(n.slice)]
        if isinstance(n, ast.Slice):
            # Slice objects are internal and are never returned as JSON values.
            raise ValueError('Internal slice handling required')
        if isinstance(n, ast.UnaryOp):
            functions = {ast.Not: operator.not_, ast.USub: operator.neg, ast.UAdd: operator.pos}
            if type(n.op) in functions: return functions[type(n.op)](go(n.operand))
        if isinstance(n, ast.BinOp):
            left, right = go(n.left), go(n.right)
            if isinstance(n.op, ast.Mult) and isinstance(left, (str, list)):
                if type(right) is not int or not 0 <= right <= 1000 or len(left)*right > 4000:
                    raise ValueError('Sequence multiplication exceeds limit')
            if isinstance(n.op, ast.Mult) and isinstance(right, (str, list)):
                raise ValueError('Put the sequence on the left of multiplication')
            functions = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
                         ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
            if type(n.op) in functions: return functions[type(n.op)](left, right)
        if isinstance(n, ast.BoolOp):
            value = go(n.values[0])
            for child in n.values[1:]:
                if isinstance(n.op, ast.And) and not value: return value
                if isinstance(n.op, ast.Or) and value: return value
                value = go(child)
            return value
        if isinstance(n, ast.Compare):
            functions = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
                         ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
                         ast.In: lambda a,b:a in b, ast.NotIn: lambda a,b:a not in b}
            left = go(n.left)
            for op, child in zip(n.ops, n.comparators):
                right = go(child)
                if type(op) not in functions: raise ValueError('Unsupported comparison')
                if not functions[type(op)](left, right): return False
                left = right
            return True
        if isinstance(n, ast.IfExp): return go(n.body if go(n.test) else n.orelse)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and not n.keywords:
            functions = {'sum': sum, 'len': len, 'min': min, 'max': max, 'all': all, 'any': any,
                         'sorted': sorted, 'reverse': lambda x:x[::-1],
                         'join': lambda separator,items:separator.join(items),
                         'split': lambda text,separator:text.split(separator),
                         'invert': self.invert,
                         'unique': lambda items:list(dict.fromkeys(items)),
                         'enumerate': lambda items:list(map(list, enumerate(items)))}
            functions['range'] = self.bounded_range
            if n.func.id in functions: return functions[n.func.id](*[go(a) for a in n.args])
        # Accept the common literal-separator idiom without exposing arbitrary
        # attribute lookup, descriptors, methods, or model-controlled objects.
        if (isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and
                isinstance(n.func.value,ast.Constant) and type(n.func.value.value) is str and
                n.func.attr=='join' and len(n.args)==1 and not n.keywords):
            return n.func.value.value.join(go(n.args[0]))
        if isinstance(n, ast.ListComp) and len(n.generators) == 1:
            gen = n.generators[0]
            if gen.is_async or not isinstance(gen.target, (ast.Name,ast.Tuple,ast.List)):
                raise ValueError('Use one simple comprehension variable')
            items = go(gen.iter)
            if not isinstance(items, (list, str, dict)) or len(items)>1000:
                raise ValueError('Comprehension input exceeds limit')
            result = []
            for item in items:
                local = dict(env)
                if isinstance(gen.target,ast.Name): local[gen.target.id]=item
                else:
                    if not all(isinstance(t,ast.Name) for t in gen.target.elts) or len(gen.target.elts)!=len(item):
                        raise ValueError('Comprehension unpacking mismatch')
                    local.update({t.id:v for t,v in zip(gen.target.elts,item)})
                if all(self.visit(c, local) for c in gen.ifs):
                    result.append(self.visit(n.elt, local))
                    self.check(result)
            return result
        raise ValueError('Unsupported expression: '+type(n).__name__)

    @staticmethod
    def bounded_range(*args):
        value=range(*args)
        if len(value)>1000: raise ValueError('Range exceeds 1000 items')
        return list(value)

    @staticmethod
    def invert(mapping):
        result = {v:k for k,v in mapping.items()}
        if len(result)!=len(mapping): raise ValueError('Mapping is not one-to-one')
        return result


def run(arguments):
    engine = Interpreter()
    variables = arguments.get('variables', {})
    if not isinstance(variables, dict): raise ValueError('variables must be an object')
    engine.check(variables)
    if 'expression' in arguments:
        return {'result':engine.expression(arguments['expression'], variables)}
    state = arguments.get('state')
    steps = arguments.get('steps')
    items = arguments.get('items')
    if items is not None:
        if not isinstance(items,list) or len(items)>40: raise ValueError('At most 40 items')
        steps = [arguments.get('update')]*len(items)
    if not isinstance(steps, list) or len(steps)>40:
        raise ValueError('Supply expression or at most 40 state update expressions')
    trace = [engine.check(state)]
    for index, expression in enumerate(steps):
        local = dict(variables, state=state, step=index)
        if items is not None: local['item']=items[index]
        state = engine.expression(expression, local)
        trace.append(state)
        engine.check(trace)
        if arguments.get('stop_when') and engine.expression(arguments['stop_when'], dict(variables,state=state,step=index)):
            break
    return {'result':state, 'trace':trace}
