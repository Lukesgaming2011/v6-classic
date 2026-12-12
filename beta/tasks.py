"""Persist compact task progress alongside its chat, including temporary isolation."""
import json
import hashlib
import ast
from pathlib import Path
import re
import time
import uuid
import httpx


def coding_request(text):
    return bool(re.search(
        r'\b(?:code\s+(?:me|a|an|the|this|it)|(?:write|build|make|create|implement|develop|debug|fix|refactor|generate)\b[^.!?\n]{0,100}\b(?:code|script|program|app|game|website|function|component|class|html|css|python|javascript|sql|bug))\b',
        text, re.I,
    ))


class TaskHub:
    def __init__(self,store,engine):self.store=store;self.engine=engine;self.live={}
    def db(self,chat):
        return self.store.for_chat(chat)
    def save(self,run):
        if run.get('discarded'):return
        with self.db(run['chat_id']).db() as db:db.execute('INSERT OR REPLACE INTO task_runs VALUES(?,?,?,?)',(run['id'],run['chat_id'],run['message_id'],json.dumps(run)))
    def create(self,chat,message,coding=False):
        run=dict(id=uuid.uuid4().hex,chat_id=chat,message_id=message,state='starting',events=[],active_actions=0,cancelled=False,upstream=False,coding=coding,created=time.time())
        self.live[run['id']]=run;self.save(run);return run
    def records(self,chat):
        with self.db(chat).db() as db:rows=db.execute('SELECT data FROM task_runs WHERE chat_id=?',(chat,)).fetchall()
        result=[]
        for row in rows:
            run=json.loads(row[0])
            if run['id'] not in self.live and run['state'] in ('starting','running','stopping'):run['state']='interrupted';run['active_actions']=0;run['telemetry_unavailable']=True
            result.append(run)
        return result
    def recent(self):
        with self.store.saved.db() as db:
            rows=db.execute('''SELECT t.data,c.title,m.status,m.text FROM task_runs t
                JOIN chats c ON c.id=t.chat_id JOIN messages m ON m.id=t.message_id
                ORDER BY m.created DESC LIMIT 12''').fetchall()
        result=[]
        for row in rows:
            run=json.loads(row['data'])
            current=self.live.get(run['id'],run)
            status=current['state']
            if row['status'] in ('error','interrupted'):status=row['status']
            elif row['status']=='complete' and current.get('elapsed_seconds') is not None:status='completed'
            elif status in ('starting','running','stopping') and run['id'] not in self.live:status='interrupted'
            output=next((event.get('path') for event in reversed(current['events']) if event.get('kind')=='verified_file'),None)
            result.append(dict(id=run['id'],chatId=run['chat_id'],messageId=run['message_id'],title=row['title'],
                               phase='Image' if run.get('image') else 'Coding' if run.get('coding') else 'Reply',state=status,created=run.get('created'),
                               elapsed=current.get('elapsed_seconds'),output=output,
                               error=row['text'][:400] if status=='error' else None))
        return result

    def find(self,key):
        if key in self.live:
            run=self.live[key];self.store.chat(run['chat_id']);return run
        for chat in self.store.chats():
            for run in self.records(chat['id']):
                if run['id']==key:return run
        raise KeyError('Task not found')

    def recover(self,key):
        run=self.find(key)
        if run['state'] not in ('interrupted','failed','stopped') or run.get('active_actions'):
            return {'files':[]}
        latest={}
        receipts=[]
        if re.fullmatch(r'[a-f0-9]{32}',key) and not self.store.chat(run['chat_id'])['temporary']:
            try:receipts=json.loads((self.store.saved.root/'task-receipts'/(key+'.json')).read_text(encoding='utf-8'))
            except (OSError,ValueError):pass
        for event in [*receipts,*run.get('events',[])]:
            if event.get('kind')=='verified_file' and event.get('path'):
                latest[event['path']]=event
        files=[]
        for path,event in list(latest.items())[-20:]:
            digest=event.get('sha256')
            if not digest:continue
            try:
                file=Path(path)
                if not file.is_absolute() or not file.is_file():raise OSError()
                with file.open('rb') as stream:data=stream.read(102401)
                matches=len(data)<=102400 and hashlib.sha256(data).hexdigest()==digest
                syntax=None
                if matches and file.suffix.lower()=='.py':
                    try:ast.parse(data);syntax=True
                    except (SyntaxError,ValueError):syntax=False
                files.append(dict(path=path,state='matched' if matches else 'changed',python_syntax=syntax))
            except OSError:files.append(dict(path=path,state='unavailable'))
        return {'files':files}
    async def fetch(self,run,cancel=False):
        if not run['upstream'] or not getattr(self.engine,'url',None):return run
        try:
            async with httpx.AsyncClient(timeout=3,trust_env=False) as client:
                url=self.engine.url+'/v1/tasks/'+run['id']
                response=await (client.post(url+'/cancel',headers=self.engine.headers) if cancel or run['cancelled'] else client.get(url,headers=self.engine.headers))
                if response.status_code==200:
                    run.pop('telemetry_unavailable',None)
                    data=response.json();run.update({k:data[k] for k in ('state','events','active_actions') if k in data})
                    if run.get('reply_failed') and run['state']=='completed':run['state']='failed'
                elif response.status_code==404:run['telemetry_unavailable']=True
        except (httpx.HTTPError,ValueError):run['telemetry_unavailable']=True
        self.save(run);return run
    async def cancel(self,key):
        run=self.find(key)
        if run['state'] in ('completed','stopped','interrupted') and not run['active_actions']:return run
        run['cancelled']=True;run['state']='stopping' if run['upstream'] else 'stopped';self.save(run)
        return await self.fetch(run,True)


def mount(app,hub):
    @app.post('/api/tasks/{key}/recover')
    def recover(key:str):return hub.recover(key)
    @app.get('/api/tasks/{key}')
    async def status(key:str):return await hub.fetch(hub.find(key))
    @app.post('/api/tasks/{key}/cancel')
    async def cancel(key:str):return await hub.cancel(key)
