"""Disposable, labelled UI fixture. No real model, memory or host tools."""
import argparse
import asyncio
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from beta.server import create_app
import uvicorn


class PreviewHandler(BaseHTTPRequestHandler):
    failures=set()
    def log_message(self,*args):pass
    def _authenticated(self):return self.headers.get('Authorization')=='Bearer synthetic-ui-fixture'
    def do_GET(self):
        from helpers.task_runtime import handle
        if not handle(self,'GET'):self.send_error(404)
    def do_POST(self):
        from helpers.task_runtime import handle,request_scope,TaskCancelled
        if handle(self,'POST'):return
        with request_scope(self):
            try:return self.reply()
            except TaskCancelled:return
    def reply(self):
        body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        query=next((m['content'] for m in reversed(body['messages']) if m['role']=='user'),'')
        if not isinstance(query,str):query='Media preview'
        from helpers.task_runtime import tracked,emit,checkpoint
        if 'conversation preview' not in query.lower():
            tracked('preview_fixture',{'action':'read'},lambda: (time.sleep(30 if 'slow task preview' in query.lower() else .2) or 'Fixture observation read'))
        checkpoint();emit('verification','Fixture response checks passed',status='passed')
        frames=[]
        if 'retry preview' in query.lower() and query not in self.failures:
            self.failures.add(query);frames=['data: '+json.dumps({'error':'Preview interruption. Use Try again to continue.'})+'\n\n']
        else:
            text=('This is a **local interface preview**, using a test response.\n\n'
                  'A little structure can make a big idea easier to start.\n\n'
                  '### A simple starting point\n'
                  '1. Pick one thing you want to make.\n'
                  '2. Start with the smallest useful version.\n'
                  '3. Leave room to change your mind.\n\n'
                  '```python\nideas = ["start small", "make it useful", "keep going"]\nfor idea in ideas:\n    print(idea)\n```\n\n'
                  'What would you like to explore first?')
            if 'music receipt preview' in query.lower():text='Favorites playlist playback requested in Supersonic (fixture only).'
            for index in range(0,len(text),26):
                frames.append('data: '+json.dumps({'choices':[{'delta':{'content':text[index:index+26]}}]})+'\n\n')
            frames.append('data: [DONE]\n\n')
        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
        try:
            for frame in frames:
                checkpoint();self.wfile.write(frame.encode());self.wfile.flush();time.sleep(.12)
        except (BrokenPipeError,ConnectionResetError):pass


class PreviewEngine:
    def __init__(self, data_root=None):
        from beta.models import ModelCatalog
        self.catalog=ModelCatalog(ROOT,(data_root or ROOT/'logs/ui-polish/preview-data')/'models.json')
        self.server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.url=f'http://127.0.0.1:{self.server.server_port}';self.headers={'Authorization':'Bearer synthetic-ui-fixture'}
    @property
    def model(self):return self.catalog.current()
    async def select_model(self,key):return self.catalog.select(key)
    async def status(self):return dict(state='ready',label='UI preview — synthetic responses, no model connected',temporary_chat=True)
    async def start(self):return await self.status()
    async def ensure_ready(self):pass
    async def close(self):await asyncio.to_thread(self.server.shutdown);self.server.server_close()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--port',type=int,default=18908);parser.add_argument('--synthetic-media',action='store_true');parser.add_argument('--synthetic-transcode',action='store_true');parser.add_argument('--synthetic-learning',action='store_true');args=parser.parse_args()
    data_root=ROOT/'logs/ui-polish/preview-data'
    app=create_app(data_root,PreviewEngine(data_root));store=app.state.store
    if args.synthetic_learning:
        import beta.idle_learning as learning
        original_cases=learning.practice_cases;answers={};training=set()
        def fixture_cases(seed,**kwargs):
            splits=original_cases(seed,**kwargs)
            answers.update({t['prompt']:t['expected'] for cases in splits.values() for t in cases})
            training.update(t['prompt'] for t in splits['train']);return splits
        learning.practice_cases=fixture_cases
        learner=app.state.idle_learning
        async def fixture_generate(messages):
            learner.calls+=1
            for count in (0,12,24):
                learner.progress(received_chars=count);await asyncio.sleep(.4)
            if 'Write a concise reusable' in messages[0]['content']:return 'Synthetic fixture lesson: track state and check each operation.'
            if 'Sandbox exploration.' in messages[0]['content']:
                if any('Observed sandbox result' in m['content'] for m in messages):return json.dumps(dict(topic='Synthetic UI fixture',result='Sandbox code returned 55',checked='Summed integers 1 through 10 in the actual WASM worker.'))
                return json.dumps(dict(tool='run_code',arguments=dict(code='Array.from({length:10},(_,i)=>i+1).reduce((a,b)=>a+b,0)')))
            prompt=messages[1]['content']
            return json.dumps(answers[prompt]) if prompt in training or 'Candidate method' in messages[0]['content'] else 'null'
        learner.generate=fixture_generate
        original_status=learner.status
        learner.status=lambda:dict(original_status(),phase='Synthetic UI preview · '+learner.phase)
    if args.synthetic_transcode:
        class FixtureQueue:
            job=dict(id='fixture-encode',state='running',phase='Transcoding',created=time.time(),current='Preview movie · test fixture.mkv',percent=42,item_percent=84,completed=0,total=2,eta_seconds=125,fps=48,error='')
            def list(self):return [self.job]
            def cancel(self,key):self.job.update(state='cancelled',phase='Cancelled');return self.job
        app.state.transcodes=FixtureQueue()
    if args.synthetic_media:
        app.state.media_request=lambda action,value=None:({'active':True,'current':'fixture-music','sessions':[{
            'id':'fixture-music','app_id':'fixture-supersonic','source':'Supersonic','title':'Fixture song · isolated test',
            'artist':'Preview artist','kind':'music','playing':True,'status':'Playing','controls':{},'position':12,'duration':120}]} if action=='now_playing' else {'status':'error','error':'Controls are disabled in this fixture.'})
    import wave
    demo=app.state.library.files/'V6 player preview.wav'
    if not demo.exists():
        with wave.open(str(demo),'wb') as audio:
            audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(8000);audio.writeframes(b'\0\0'*8000*30)
    app.state.library.add(demo,'A quiet moment · player preview')
    memory=ROOT/'logs/ui-polish/preview-data/personal-memory/memory.json'
    if not memory.exists():
        memory.parent.mkdir(parents=True,exist_ok=True);memory.write_text(json.dumps({'user_facts':['Fixture fact: this is isolated test memory.'],'preferences':['Fixture preference: concise replies.']}),encoding='utf-8')
    if not store.saved.chats():
        for title,days in [('A small weekend project',0),('Notes for a fresh start',1),('Ideas, collected',5)]:
            chat=store.create();store.rename(chat['id'],title)
            if days==0:
                store.add(chat['id'],'user','I want to make a little space for a new project. Where should I begin?')
                store.add(chat['id'],'assistant','This is a **local interface preview**.\n\nStart with something small enough to finish, and interesting enough to return to.\n\n### Make it tangible\n- Name the idea in one sentence.\n- Choose one useful feature.\n- Give yourself a first, small milestone.\n\nWe can figure out the rest together.')
            with store.saved.db() as db:db.execute('UPDATE chats SET updated=? WHERE id=?',(time.time()-days*86400,chat['id']))
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=args.port,log_level='warning'))
    @app.post('/__preview_stop')
    async def stop():server.should_exit=True;return {'stopping':True}
    print(f'UI PREVIEW ONLY: http://127.0.0.1:{args.port}',flush=True);server.run()


if __name__=='__main__':main()
