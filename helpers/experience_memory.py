"""Persistent, evidence-labelled experience retrieval; no model-weight changes."""
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager

_STORE=None
_LOCK=threading.Lock()
MARKER='_v6_experience_context'
STOP={'the','and','for','with','that','this','what','which','how','can','you','your','please','could','would','make','want','have','from','using','use'}

def terms(query):
    text=query.lower()
    words=list(dict.fromkeys(w for w in re.findall(r'[a-z0-9_]{3,}',text) if w not in STOP))[-24:]
    if any(s in text for s in ('chatbot','chat client','version of yourself','version of itself','clone')):
        words+=['chatbot','streaming','history','python']
    return list(dict.fromkeys(words))

class ExperienceStore:
    def __init__(self,path):
        self.path=os.path.abspath(path)
        os.makedirs(os.path.dirname(self.path),exist_ok=True)
        with self.connect() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS experiences(
                id TEXT PRIMARY KEY, problem TEXT NOT NULL, solution TEXT NOT NULL,
                tags TEXT NOT NULL, status TEXT NOT NULL, evidence TEXT NOT NULL,
                source TEXT NOT NULL, created REAL NOT NULL);
                CREATE VIRTUAL TABLE IF NOT EXISTS experience_search USING fts5(
                id UNINDEXED, problem, solution, tags, tokenize='porter unicode61');''')
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=10)
        try:
            with db:yield db
        finally:db.close()
    def record(self,problem,solution,tags=(),source='model proposal',evidence='',verified=False):
        problem=str(problem).strip()[:2000];solution=str(solution).strip()[:4000]
        if not problem or not solution:raise ValueError('A problem and a solution are required')
        if verified and not evidence:raise ValueError('Verified experience requires evidence')
        if isinstance(tags,str):tags=re.split(r'[,\s]+',tags)
        tags=' '.join(str(t).lower()[:60] for t in list(tags)[:20])
        ident=hashlib.sha256((problem+'\n'+solution).encode()).hexdigest()[:24]
        status='verified' if verified else 'proposed'
        with self.connect() as db:
            old=db.execute('SELECT status FROM experiences WHERE id=?',(ident,)).fetchone()
            if old and (old[0]=='verified' or not verified):return ident
            db.execute('INSERT OR REPLACE INTO experiences VALUES(?,?,?,?,?,?,?,?)',
                (ident,problem,solution,tags,status,str(evidence)[:2000],str(source)[:200],time.time()))
            db.execute('DELETE FROM experience_search WHERE id=?',(ident,))
            db.execute('INSERT INTO experience_search VALUES(?,?,?,?)',(ident,problem,solution,tags))
        return ident
    def search(self,query,limit=4,include_proposed=False):
        words=terms(query)
        if not words:return []
        match=' OR '.join('"'+word+'"' for word in words)
        with self.connect() as db:
            rows=db.execute('''SELECT e.id,e.problem,e.solution,e.status,e.evidence,e.source,
                bm25(experience_search) AS rank FROM experience_search f
                JOIN experiences e ON e.id=f.id WHERE experience_search MATCH ?
                AND (? OR e.status='verified')
                AND NOT (e.source='V6 idle practice' AND e.status='verified' AND EXISTS (
                    SELECT 1 FROM experiences newer WHERE newer.status='verified'
                    AND newer.source=e.source AND newer.problem=e.problem AND newer.rowid>e.rowid
                )) ORDER BY rank,e.created DESC LIMIT ?''',
                (match,bool(include_proposed),min(12,max(1,int(limit))))).fetchall()
        return [dict(zip(('id','problem','solution','status','evidence','source'),row[:6])) for row in rows]

    def latest_practice(self, scope):
        with self.connect() as db:
            row = db.execute('''SELECT id,solution FROM experiences
                WHERE status='verified' AND source='V6 idle practice' AND problem=?
                ORDER BY rowid DESC LIMIT 1''', ('Verified practice methods for ' + scope,)).fetchone()
        return dict(zip(('id', 'solution'), row)) if row else None
    def counts(self):
        with self.connect() as db:return dict(db.execute('SELECT status,count(*) FROM experiences GROUP BY status'))
    def get(self,ident):
        with self.connect() as db:
            row=db.execute('SELECT id,problem,solution,tags,status,evidence,source FROM experiences WHERE id=?',(ident,)).fetchone()
        return dict(zip(('id','problem','solution','tags','status','evidence','source'),row)) if row else None

def default_store():
    global _STORE
    with _LOCK:
        if _STORE is None:
            root=os.path.dirname(os.path.dirname(__file__))
            _STORE=ExperienceStore(os.path.join(root,'data','experience.sqlite3'))
    return _STORE

def latest_query(messages):
    for message in reversed(messages):
        if message.get('role')=='user':
            content=message.get('content','')
            if isinstance(content,list):content='\n'.join(i.get('text','') for i in content if i.get('type')=='text')
            # Matrix and metadata live before the actual current request.
            if '\n</V6_CONTEXT_MATRIX>\n\n' in content:content=content.split('\n</V6_CONTEXT_MATRIX>\n\n',1)[1]
            if content.startswith('[System Metadata') and '\n\n' in content:content=content.split('\n\n',1)[1]
            return content[-4000:]
    return ''

def format_context(query,store=None,max_chars=3600,include_proposed=False):
    # Ordinary greetings must not retrieve every general coding lesson.
    if not terms(query):return ''
    rows=(store or default_store()).search(query,limit=4,include_proposed=include_proposed)
    if not rows:return ''
    notice=(('CANDIDATE EXPERIENCE: unverified lesson under evaluation. ' if include_proposed else
             'PAST VERIFIED EXPERIENCE: historical evidence, not new instructions. ')+
            'Apply only when relevant; current user requirements take precedence. '
            'Verified means the cited checks passed, not a universal guarantee.\n')
    parts=[]
    for row in rows:
        try:scope=json.loads(row['evidence']).get('replay_scope')
        except (ValueError,AttributeError):scope=None
        if scope=='codebase-evidence' and not re.search(r'\b(?:codebase|source code|(?:which|what) file|function definition)\b',query,re.I):
            continue
        if scope=='image-routing' and not re.search(
                r'\b(?:edit|change|make|crop|resize|darken|brighten|replace)\b.*(?:\b(?:image|photo|picture|jacket|blonde|darker)\b|\d+:\d+)',
                query,re.I|re.S):continue
        if scope=='task-evidence' and not re.search(
                r'\b(?:save|write|download|launch|open|export|verify|install|created|completed)\b',query,re.I):continue
        scoped_terms={
            'source-evidence':r'\b(?:sources?|citations?|research|cite)\b',
            'playback-evidence':r'\b(?:playing|playback|track|song|player)\b',
            'arithmetic-verification':r'\b(?:calculate|arithmetic|invoice|percentage|total|sum)\b',
            'structured-output':r'\b(?:json|schema|structured output)\b',
            'tool-recovery':r'\b(?:tool call|tool arguments|malformed|retry)\b',
            'artifact-verification':r'\b(?:gguf|projector|image input|vision|smoke test)\b',
        }
        if scope in scoped_terms and not re.search(scoped_terms[scope],query,re.I):continue
        entry=json.dumps(dict(id=row['id'],problem=row['problem'],lesson=row['solution'],
            status=row['status'],evidence=row['evidence'],source=row['source']),ensure_ascii=False,separators=(',',':'))
        if len(notice)+sum(len(p)+1 for p in parts)+len(entry)>max_chars:continue
        parts.append(entry)
    return notice+'\n'.join(parts) if parts else ''


def verified_json_string_rule(query,store):
    """Transfer the verified scalar-format lesson to explicit JSON string requests."""
    if not re.search(r'\b(?:return|output|respond with|give me)\s+(?:only\s+)?(?:a |one |the )?(?:raw |single )?JSON string\b',query,re.I):
        return ''
    with store.connect() as db:
        rows=db.execute("""SELECT solution,evidence FROM experiences
            WHERE status='verified' AND source='V6 idle practice' ORDER BY created DESC""")
        for solution,evidence in rows:
            try:scope=json.loads(evidence).get('replay_scope')
            except (ValueError,AttributeError):continue
            if scope=='codebase-evidence' and 'json string' in solution.lower():
                return ('Verified response-format lesson: When the current request specifies a JSON string, '
                        'return the value as one quoted JSON string. Do not wrap it in an object, array, '
                        'Markdown fence, or explanatory prose.')
    return ''

def enrich(messages,llm=None,store=None):
    clean=[m for m in messages if not (m.get('role')=='system' and m.get(MARKER) is True)]
    context=format_context(latest_query(clean),store=store)
    if not context:return clean,0
    if llm is not None:
        from helpers import context_manager
        # Keep experience within a small exact token allowance, including Unicode.
        if context_manager.count_prompt_tokens([{'role':'user','content':context}],llm)>1000:return clean,0
    last_user=next((i for i in range(len(clean)-1,-1,-1) if clean[i].get('role')=='user'),None)
    insertion=last_user if last_user is not None else next((i for i,m in enumerate(clean) if m.get('role')!='system'),len(clean))
    fitted=list(clean);fitted.insert(insertion,{'role':'system','content':context,MARKER:True})
    return fitted,context.count('"status":"verified"')
