"""Reusable tested JavaScript tools; manifests stay outside model-writable files."""
import hashlib
import json
from pathlib import Path
import re
import uuid
from helpers.persistent_lock import PersistentLock

BUILTINS={'run_code','write_file','read_file','list_files','calculate','reasoning_check','web_search','fetch_url','create_tool','call_tool','list_tools','inspect_tool','test_tool'}


class LearnedTools:
    def __init__(self,sandbox):
        self.sandbox=sandbox;self.root=sandbox.root.parent/'learned-tools';self.root.mkdir(parents=True,exist_ok=True)
        self.lock=PersistentLock(self.root/'registry.lock')

    def name(self,value):
        if not isinstance(value,str) or not re.fullmatch(r'[a-z][a-z0-9_]{1,63}',value) or value in BUILTINS:raise ValueError('Use a unique lowercase snake_case tool name, without replacing built-in tools.')
        return value

    def digest(self,data):return hashlib.sha256(json.dumps({k:data[k] for k in ('name','code','tests')},sort_keys=True,ensure_ascii=True).encode()).hexdigest()

    def get(self,name):
        name=self.name(name);path=self.root/(name+'.json')
        if not path.is_file():raise ValueError('No tested reusable tool has that name.')
        data=json.loads(path.read_text(encoding='utf-8'))
        if data.get('sha256')!=self.digest(data) or not data.get('verified'):raise ValueError('The saved tool does not match its tested revision.')
        return data

    def list(self):
        result=[]
        for path in self.root.glob('*.json'):
            try:
                data=self.get(path.stem);result.append({k:data.get(k) for k in ('name','description','arguments','revision','test_count')})
            except (ValueError,KeyError,OSError):continue
        return result

    async def call(self,name,args):
        data=self.get(name)
        return await self.run(data['code'],args)

    async def run(self,code,args):
        if not isinstance(args,dict):raise ValueError('Tool inputs must be a JSON object.')
        script='const args=JSON.parse('+json.dumps(json.dumps(args,ensure_ascii=True))+');\n'+code+'\n;execute(args);'
        return await self.sandbox.run_code(script)

    async def create(self,args):
        name=self.name(args.get('name',args.get('tool_name','')));code=args.get('code','');tests=args.get('tests',[])
        if not isinstance(code,str) or not code.strip():raise ValueError('Supply JavaScript defining function execute(args).')
        if not isinstance(tests,list) or len(tests)<3:raise ValueError('Provide at least three distinct test cases: {arguments:{...},expected:...}.')
        inputs=[]
        for case in tests:
            if not isinstance(case,dict) or not isinstance(case.get('arguments'),dict) or 'expected' not in case:raise ValueError('Each test needs arguments and an expected JSON result.')
            inputs.append(json.dumps(case['arguments'],sort_keys=True,allow_nan=False))
        if len(set(inputs))!=len(inputs):raise ValueError('Tests must use distinct inputs.')
        evidence=[]
        for case in tests:
            observed=await self.run(code,case['arguments'])
            # JSON types/values must match; booleans are not numbers.
            actual=json.dumps(observed.get('result'),sort_keys=True,allow_nan=False)
            expected=json.dumps(case['expected'],sort_keys=True,allow_nan=False)
            passed=observed.get('status')=='success' and actual==expected
            evidence.append(dict(passed=passed,arguments=case['arguments'],expected=case['expected'],observed=observed))
            if not passed:return dict(status='error',verified=False,name=name,error='Candidate failed a real sandbox test. The previous active revision is unchanged.',tests=evidence)
        with self.lock:
            path=self.root/(name+'.json');old=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
            data=dict(name=name,code=code,tests=tests,description=str(args.get('description',''))[:600],arguments=args.get('arguments',{}),
                      verified=True,test_count=len(tests),revision=old.get('revision',0)+1)
            data['sha256']=self.digest(data)
            temp=self.root/(uuid.uuid4().hex+'.tmp');temp.write_text(json.dumps(data,ensure_ascii=True),encoding='utf-8');temp.replace(path)
        return dict(status='success',verified=True,name=name,revision=data['revision'],test_count=len(tests),
                    note='Reusable sandbox tool saved. Passing its supplied tests does not prove correctness for every input.')

    async def execute(self,action,args):
        if action=='create':return await self.create(args)
        if action=='list':return dict(status='success',tools=self.list())
        name=args.get('name',args.get('tool_name',''))
        if action=='inspect':return dict(status='success',tool=self.get(name))
        if action=='call':return await self.call(name,args.get('arguments',{}))
        if action=='test':return await self.create(self.get(name))
        raise ValueError('Use create, list, inspect, call or test.')
