import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import uuid
from contextlib import contextmanager
from fastapi import HTTPException
from pydantic import BaseModel,Field
from helpers.persistent_lock import PersistentLock

CATEGORIES=('user_facts','preferences','interests','moods','relationships','events','learnings','past_conversations','rules')


class PersonalMemory:
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.undo,timeout=15)
        try:
            with db:yield db
        finally:db.close()
    def __init__(self,root,undo_root):
        self.root=Path(root);self.lock=PersistentLock(self.root/'memory.json.lock')
        self.undo=Path(undo_root)/'memory-undo.sqlite3';self.undo.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS undo(id TEXT PRIMARY KEY,category TEXT,value TEXT, replacement TEXT)')
            if 'replacement' not in [row[1] for row in db.execute('PRAGMA table_info(undo)')]:db.execute('ALTER TABLE undo ADD COLUMN replacement TEXT')
    def read(self):
        def load(name,default):
            path=self.root/name
            if not path.exists():return default
            data=json.loads(path.read_text(encoding='utf-8-sig'))
            if not isinstance(data,dict):raise ValueError('Personal memory has an invalid format; no changes were made')
            return data
        memory=load('memory.json',{});rules=load('user_rules.json',{'rules':[]})
        revision=hashlib.sha256(json.dumps([memory,rules],sort_keys=True).encode()).hexdigest()
        return memory,rules,revision
    def items(self):
        with self.lock:
            memory,rules,revision=self.read();items=[]
            for category in CATEGORIES:
                values=rules.get('rules',[]) if category=='rules' else memory.get(category,[])
                if not isinstance(values,list):raise ValueError('This personal memory category has an invalid format; no changes were made')
                for index,value in enumerate(values):
                    key=f'{category}:{index}:'+hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()[:16]
                    fields={'text':value} if isinstance(value,str) else {k:v for k,v in value.items() if k in ('summary','problem','solution') and isinstance(v,str)} if isinstance(value,dict) else {}
                    items.append(dict(id=key,category=category,fields=fields,editable=bool(fields),text='\n'.join(fields.values()) or json.dumps(value,ensure_ascii=False)))
            return dict(revision=revision,items=items)
    def write(self,category,memory,rules):
        name='user_rules.json' if category=='rules' else 'memory.json';value=rules if category=='rules' else memory
        self.root.mkdir(parents=True,exist_ok=True);path=self.root/name;temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
        temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(path)
    def change(self,key,revision,fields=None):
        with self.lock:
            listed=self.items()
            if listed['revision']!=revision:raise HTTPException(409,'Memory changed since you opened it. Refresh before editing.')
            item=next((i for i in listed['items'] if i['id']==key),None)
            if not item:raise KeyError('Memory item not found')
            memory,rules,_=self.read();category=item['category'];values=rules['rules'] if category=='rules' else memory[category];index=int(key.split(':')[1]);value=values[index]
            token=secrets.token_urlsafe(24);replacement=None
            if fields is None:values.pop(index)
            else:
                if set(fields)!=set(item['fields']) or any(not isinstance(v,str) or not v.strip() or len(v)>30000 for v in fields.values()):raise ValueError('Provide nonempty text for the displayed memory fields')
                values[index]=fields['text'].strip() if isinstance(value,str) else {**value,**fields}
            if fields is not None:replacement=values[index]
            with self.connect() as db:db.execute('INSERT INTO undo VALUES(?,?,?,?)',(token,category,json.dumps(value),json.dumps(replacement) if fields is not None else None))
            self.write(category,memory,rules);return dict(undo=token,**self.items())
    def restore(self,token):
        with self.lock:
            with self.connect() as db:
                row=db.execute('SELECT category,value,replacement FROM undo WHERE id=?',(token,)).fetchone()
                if not row:raise KeyError('Undo item not found')
                memory,rules,_=self.read();category=row[0];value=json.loads(row[1]);values=rules.setdefault('rules',[]) if category=='rules' else memory.setdefault(category,[])
                if row[2] is not None:
                    replacement=json.loads(row[2])
                    if replacement not in values:raise HTTPException(409,'The edited memory changed again. Refresh before undoing it.')
                    values[values.index(replacement)]=value
                elif value not in values:values.append(value)
                self.write(category,memory,rules);db.execute('DELETE FROM undo WHERE id=?',(token,))
            return self.items()


class Change(BaseModel):
    id:str=Field(max_length=150)
    revision:str=Field(max_length=100)
    fields:dict[str,str]|None=None
class Undo(BaseModel):token:str=Field(max_length=100)


def mount(app,memory):
    @app.get('/api/memory')
    def items():return memory.items()
    @app.post('/api/memory/change')
    def change(body:Change):return memory.change(body.id,body.revision,body.fields)
    @app.post('/api/memory/undo')
    def undo(body:Undo):return memory.restore(body.token)
