"""Report syntax separately from independently executed behavioral tests."""
import ast, hashlib, pathlib, re, subprocess, sys, time
ROOT=pathlib.Path(__file__).resolve().parents[1]
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def verify(path,test_file=None,timeout=30,root=ROOT):
    root=pathlib.Path(root).resolve()
    def resolve(value):
        p=pathlib.Path(value)
        if not p.is_absolute():p=root/p
        p=p.resolve()
        if not p.is_relative_to(root) or p.suffix!='.py':raise ValueError('Use a Python file inside the project.')
        if any(part in {'models','runtime','.venv','venv'} for part in p.relative_to(root).parts):raise ValueError('Runtime files are excluded.')
        return p
    target=resolve(path);before=digest(target)
    result={'file':str(target),'sha256':before,'syntax_checked':False,'behavior_tested':False,'tests_passed':False}
    try:ast.parse(target.read_text(encoding='utf-8-sig'),filename=str(target));result['syntax_checked']=True
    except (SyntaxError,UnicodeError) as exc:result['error']=str(exc);return result
    if test_file is None:return result
    test=resolve(test_file);test_before=digest(test)
    result['test_file']=str(test);result['test_sha256']=test_before
    began=time.monotonic()
    try:
        run=subprocess.run([sys.executable,'-B','-m','unittest','discover','-s',str(test.parent),'-p',test.name,'-v'],
            cwd=root,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=min(120,max(1,timeout)))
        output=run.stdout+'\n'+run.stderr
        match=re.search(r'Ran (\d+) tests? in',output)
        count=int(match.group(1)) if match else 0
        unchanged=digest(target)==before and digest(test)==test_before
        result.update(behavior_tested=count>0,tests_run=count,returncode=run.returncode,files_unchanged=unchanged,
            tests_passed=run.returncode==0 and count>0 and unchanged,output=output[-8000:])
    except subprocess.TimeoutExpired:result['error']='Test run timed out; not verified.'
    result['elapsed_s']=time.monotonic()-began
    return result
