"""Bounded, evaluator-guided single-file candidate search; no model judging."""
import ast,hashlib,itertools,json,pathlib,shutil,threading,time,uuid
from helpers.code_verification import verify
ROOT=pathlib.Path(__file__).resolve().parents[1]
LOCK=threading.RLock()

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def history(path,test_file,root=ROOT):
    """Return past measured candidates only when their original inputs still match."""
    root=pathlib.Path(root).resolve();paths=[]
    for value in (path,test_file):
        p=pathlib.Path(str(value));p=(p if p.is_absolute() else root/p).resolve()
        if not p.is_relative_to(root) or p.suffix!='.py' or not p.is_file():raise ValueError('Use existing project Python files.')
        paths.append(p)
    archived=root/'temp/candidate_search';entries=[]
    if not archived.exists():return {'historical_candidates':[],'scope':'Past test evidence; rerun checks before applying.'}
    reports=list(itertools.islice(archived.glob('*/report.json'),1000))
    for report in sorted(reports,key=lambda p:p.stat().st_mtime,reverse=True)[:100]:
        try:
            data=json.loads(report.read_text(encoding='utf-8'))
            hashes=data['source_hashes']
            if any(hashes.get(str(p))!=digest(p) for p in paths):continue
            # Also invalidate history when an optional smoke test changed.
            if any(not pathlib.Path(p).is_relative_to(root) or not pathlib.Path(p).is_file() or digest(pathlib.Path(p))!=h for p,h in hashes.items()):continue
            for trial in data['trials']:
                candidate=pathlib.Path(trial.get('candidate_path','')).resolve()
                if trial.get('tests_passed') and candidate.is_relative_to(archived) and candidate.is_file() and digest(candidate)==trial['sha256']:
                    entries.append({'candidate_path':str(candidate),'report_path':str(report),'sha256':trial['sha256'],'historical_tests_passed':True,'tests_run':sum(c.get('tests_run',0) for c in trial.get('checks',[]))})
                    if len(entries)>=3:break
            if len(entries)>=3:break
        except (OSError,ValueError,KeyError,TypeError):continue
    return {'historical_candidates':entries,'scope':'Past test evidence for these exact files; rerun checks before applying.'}

def evaluate(path,test_file,candidates,smoke_file=None,timeout=10,root=ROOT):
    root=pathlib.Path(root).resolve()
    def source(value):
        p=pathlib.Path(str(value));p=(p if p.is_absolute() else root/p).resolve()
        if not p.is_relative_to(root) or p.suffix!='.py' or not p.is_file():raise ValueError('Use existing Python source and test files inside V6.')
        if any(x in {'models','runtime','.venv','venv','backups','data'} for x in p.relative_to(root).parts):raise ValueError('Excluded project directory.')
        if p.stat().st_size>64000:raise ValueError('Single-file search supports files up to 64 KB.')
        return p
    target=source(path);test=source(test_file);smoke=source(smoke_file) if smoke_file else None
    if target.name.startswith('test_') or target.stem.endswith('_test'):raise ValueError('Candidates must change the implementation, not tests.')
    checks=list(dict.fromkeys([p for p in (smoke,test) if p]))
    if any(p.name==target.name for p in checks) or len({p.name for p in checks})!=len(checks):raise ValueError('Source and test filenames must be distinct.')
    # Initial version deliberately supports standalone modules with explicit tests.
    for p in checks:
        tree=ast.parse(p.read_text(encoding='utf-8-sig'))
        if not any((isinstance(n,ast.ImportFrom) and n.module==target.stem and n.level==0) or (isinstance(n,ast.Import) and any(a.name==target.stem for a in n.names)) for n in ast.walk(tree)):
            raise ValueError('Each named test must import the standalone target module directly.')
    if isinstance(candidates,str):candidates=json.loads(candidates)
    if not isinstance(candidates,list) or not 1<=len(candidates)<=3 or any(not isinstance(c,str) or len(c.encode())>24000 for c in candidates):raise ValueError('Supply a JSON array of 1–3 complete Python source strings, at most 24 KB each.')
    timeout=min(10,max(1,int(timeout)))
    with LOCK:
        before={str(p):digest(p) for p in [target]+checks}
        folder=root/'temp/candidate_search'/uuid.uuid4().hex;folder.mkdir(parents=True)
        result={'task_source':str(target),'test_file':str(test),'source_hashes':before,'trials':[], 'selected_candidate':None,'applied':False,'scope':'Only these tests; passing is not a general correctness guarantee.'}
        fingerprints={};deadline=time.monotonic()+30
        for i,code in enumerate(candidates):
            trial={'index':i,'sha256':hashlib.sha256(code.encode()).hexdigest(),'tests_passed':False};result['trials'].append(trial)
            try:
                tree=ast.parse(code);trial['syntax_checked']=True
            except SyntaxError as exc:
                trial.update(syntax_checked=False,error=str(exc),stage='syntax');continue
            fingerprint=hashlib.sha256(ast.dump(tree,include_attributes=False).encode()).hexdigest();trial['ast_hash']=fingerprint
            if fingerprint in fingerprints:
                trial.update(stage='duplicate',duplicate_of=fingerprints[fingerprint]);continue
            fingerprints[fingerprint]=i
            if time.monotonic()>=deadline:trial.update(stage='budget',error='30-second batch evaluation budget exhausted.');continue
            directory=folder/str(i);directory.mkdir();candidate=directory/target.name;candidate.write_text(code,encoding='utf-8',newline='\n')
            trial['candidate_path']=str(candidate);trial['stage']='tests';trial['checks']=[]
            for check in checks:shutil.copy2(check,directory/check.name)
            for check in checks:
                remaining=int(deadline-time.monotonic())
                if remaining<1:trial.update(stage='budget',error='Batch evaluation budget exhausted.');break
                measured=verify(str(candidate),str(directory/check.name),min(timeout,remaining),root=directory)
                measured['check_source']=str(check);trial['checks'].append(measured)
                if not measured.get('tests_passed'):break
            else:
                trial['tests_passed']=True
                if result['selected_candidate'] is None:result['selected_candidate']=i
            # Copied checks must stay exactly equal to their original pinned contents.
            if any(digest(directory/p.name)!=before[str(p)] for p in checks):trial.update(tests_passed=False,error='Candidate changed copied tests.');result['selected_candidate']=None
        result['originals_unchanged']=all(digest(pathlib.Path(p))==h for p,h in before.items())
        if not result['originals_unchanged']:
            result['selected_candidate']=None
            for trial in result['trials']:trial['tests_passed']=False
            result['error']='Original source or tests changed during evaluation; no candidate verified.'
        # Recompute after all checks so late invalidation cannot hide another passing candidate.
        if result['originals_unchanged']:
            result['selected_candidate']=next((t['index'] for t in result['trials'] if t['tests_passed']),None)
        result['report_path']=str(folder/'report.json')
        pathlib.Path(result['report_path']).write_text(json.dumps(result,indent=2),encoding='utf-8')
        return result
