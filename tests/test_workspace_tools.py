import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
import subprocess
import sys
import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from fastapi import HTTPException
from fastapi.testclient import TestClient
from helpers import task_runtime as runtime
from helpers.tool_sandbox import execute_sandboxed
from helpers.tool_executor import execute_ordered_tool_calls
from helpers.desktop_contract import DesktopContract
from beta.memory import PersonalMemory
from beta.models import ModelCatalog
from beta.profiles import Profiles
from beta.server import create_app


class RuntimeTests(unittest.TestCase):
    def setUp(self):self.task=runtime.Task('f'*32);self.token=runtime.CURRENT.set(self.task)
    def tearDown(self):runtime.CURRENT.reset(self.token)
    def test_trace_describes_actual_tool_results_without_arguments(self):
        result=runtime.tracked('sample',{'action':'read','secret':'private-value'},lambda:json.dumps({'status':'success','verified':True}))
        events=self.task.snapshot()['events'];self.assertEqual(events[-1]['kind'],'tool_finished');self.assertTrue(events[-1]['verified'])
        self.assertNotIn('private-value',json.dumps(events))
    def test_stop_prevents_later_actions(self):
        self.task.cancel();calls=[]
        with self.assertRaises(runtime.TaskCancelled):runtime.tracked('sample',{},lambda:calls.append(1))
        self.task.finish();self.assertEqual(calls,[]);self.assertEqual(self.task.state,'stopped')
    def test_timed_out_action_stays_stopping_until_worker_exits(self):
        release=threading.Event();entered=threading.Event()
        def action(args):entered.set();release.wait(3);return 'done'
        try:
            result=execute_sandboxed('workspace-fixture',action,{},timeout_seconds=.02)
            self.assertTrue(entered.is_set());self.assertIn('execution_may_continue',result)
            self.task.cancel();self.task.finish();self.assertEqual(self.task.state,'stopping')
        finally:release.set()
        for _ in range(100):
            if self.task.state=='stopped':break
            time.sleep(.01)
        self.assertEqual(self.task.state,'stopped')
    def test_parallel_reads_keep_the_request_context(self):
        def run(name,args):return runtime.tracked(name,args,lambda:runtime.CURRENT.get().id)
        results=execute_ordered_tool_calls([('first',{}),('second',{})],run,lambda *args:True)
        self.assertEqual(results,[self.task.id,self.task.id]);self.assertEqual(len([e for e in self.task.events if e['kind']=='tool_started']),2)
    def test_bounded_event_sequences_stay_unique(self):
        for _ in range(520):self.task.add('test','Fixture event')
        sequences=[e['sequence'] for e in self.task.events];self.assertEqual(len(sequences),500);self.assertEqual(len(set(sequences)),500)
    def test_native_task_endpoints_require_auth_and_acknowledge_stop(self):
        task=self.task
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def _authenticated(self):
                if self.headers.get('Authorization')=='Bearer fixture':return True
                self.send_error(401);return False
            def do_GET(self):runtime.handle(self,'GET')
            def do_POST(self):runtime.handle(self,'POST')
        runtime.TASKS[task.id]=task;server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            connection=http.client.HTTPConnection(*server.server_address,timeout=3)
            connection.request('GET','/v1/tasks/'+task.id);response=connection.getresponse();self.assertEqual(response.status,401);response.read()
            connection.request('POST','/v1/tasks/'+task.id+'/cancel',headers={'Authorization':'Bearer fixture'});response=connection.getresponse();data=json.loads(response.read())
            self.assertEqual(data['state'],'stopping');self.assertTrue(task.cancelled.is_set());connection.close()
        finally:server.shutdown();server.server_close();runtime.TASKS.pop(task.id,None)


class RecoveryTests(unittest.TestCase):
    def test_failed_click_reinspects_then_uses_observed_accessibility_target(self):
        policy=DesktopContract();policy.install('Click the Save button',[])
        policy.observe('control_desktop',{'action':'see_and_click','target':'Save'},'Error: not found',{})
        calls,_=policy.select([('control_desktop',{'action':'click_screen_coordinate','x':1,'y':2})],{})
        self.assertEqual(calls[0][1]['action'],'inspect_ui_elements')
        policy.observe(*calls[0],"[Button] 'Save'",{})
        calls,_=policy.select([('control_desktop',{'action':'see_and_click','target':'Save'})],{})
        self.assertEqual(calls[0][1]['action'],'click_ui_element');self.assertTrue(calls[0][1]['exact'])
    def test_unknown_timeout_outcome_is_not_retried(self):
        policy=DesktopContract();policy.install('Click the Save button',[])
        policy.observe('control_desktop',{'action':'see_and_click','target':'Save'},'Error: timed out; execution_may_continue',{})
        self.assertIsNone(policy.reinspect);self.assertEqual(policy.feedback("I couldn't verify that click after the timeout."),'')


class PersonalMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        (self.root/'memory.json').write_text(json.dumps({'user_facts':['Fixture fact'],'learnings':[{'problem':'Old problem','solution':'Old solution','timestamp':'unchanged'}]}))
        self.memory=PersonalMemory(self.root,self.root/'undo')
    def test_edit_and_undo_replace_instead_of_duplicate(self):
        data=self.memory.items();item=next(i for i in data['items'] if i['category']=='user_facts')
        changed=self.memory.change(item['id'],data['revision'],{'text':'Corrected fact'})
        restored=self.memory.restore(changed['undo']);facts=[i['text'] for i in restored['items'] if i['category']=='user_facts']
        self.assertEqual(facts,['Fixture fact'])
    def test_remove_and_undo_recover_only_the_removed_item(self):
        data=self.memory.items();item=data['items'][0];changed=self.memory.change(item['id'],data['revision'])
        self.assertNotIn(item['text'],[i['text'] for i in changed['items']]);restored=self.memory.restore(changed['undo'])
        self.assertIn(item['text'],[i['text'] for i in restored['items']])
    def test_stale_revision_rejects_edit_without_overwriting_new_memory(self):
        data=self.memory.items();raw=json.loads((self.root/'memory.json').read_text());raw['user_facts'].append('New concurrent fact');(self.root/'memory.json').write_text(json.dumps(raw))
        with self.assertRaises(HTTPException) as error:self.memory.change(data['items'][0]['id'],data['revision'],{'text':'Overwritten'})
        self.assertEqual(error.exception.status_code,409);self.assertIn('New concurrent fact',(self.root/'memory.json').read_text())
    def test_learning_edits_preserve_metadata(self):
        data=self.memory.items();item=next(i for i in data['items'] if i['category']=='learnings')
        self.memory.change(item['id'],data['revision'],{'problem':'New problem','solution':'New solution'})
        self.assertEqual(json.loads((self.root/'memory.json').read_text())['learnings'][0]['timestamp'],'unchanged')
    def test_invalid_memory_json_is_not_silently_replaced(self):
        (self.root/'memory.json').write_text('broken')
        with self.assertRaises(ValueError):self.memory.items()
        self.assertEqual((self.root/'memory.json').read_text(),'broken')
    def test_independent_memory_writers_do_not_lose_updates(self):
        path=self.root/'counter.json';path.write_text('0')
        code="""import json,sys,time
from pathlib import Path
from helpers.persistent_lock import PersistentLock
p=Path(sys.argv[1]);lock=PersistentLock(str(p)+'.lock')
for _ in range(10):
 with lock:
  count=json.loads(p.read_text());time.sleep(.005);p.write_text(json.dumps(count+1))
"""
        root=Path(__file__).resolve().parents[1]
        processes=[subprocess.Popen([sys.executable,'-c',code,str(path)],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) for _ in range(2)]
        for process in processes:
            _,error=process.communicate(timeout=10);self.assertEqual(process.returncode,0,error.decode())
        self.assertEqual(json.loads(path.read_text()),20)


class WorkspaceApiTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        (self.root/'models').mkdir();(self.root/'models/gemma-4-12b-it-Q4_K_M.gguf').write_bytes(b'GGUFfixture');(self.root/'models/text.gguf').write_bytes(b'GGUFfixture')
        class Engine:
            external=False
            def __init__(inner):inner.catalog=ModelCatalog(self.root,self.root/'selected.json')
            @property
            def model(inner):return inner.catalog.current()
            async def select_model(inner,key):return inner.catalog.select(key)
            async def close(inner):pass
            async def status(inner):return {'state':'offline'}
        self.engine=Engine();self.app=create_app(self.root/'data',self.engine)
        self.client=TestClient(self.app);self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None);self.client.get('/');self.headers={'X-V6-Beta':'1'}
    def test_profiles_apply_and_reject_incompatible_media_model(self):
        profile=self.client.get('/api/profiles').json()[0];model=next(m for m in self.engine.catalog.items() if not m['media'])
        saved=self.client.post('/api/profiles/quick',headers=self.headers,json={'model_id':model['id']});self.assertEqual(saved.status_code,200)
        self.assertEqual(self.client.post('/api/profiles/quick/apply',headers=self.headers).status_code,200);self.assertEqual(self.engine.model['id'],model['id'])
        self.assertEqual(self.client.post('/api/profiles/images',headers=self.headers,json={'model_id':model['id']}).status_code,400)
        self.assertTrue(next(p for p in self.client.get('/api/profiles').json() if p['id']=='quick')['active'])
    def test_task_history_persists_and_temporary_progress_is_isolated(self):
        saved=self.client.post('/api/chats',headers=self.headers).json()['id'];temporary=self.client.post('/api/chats',headers=self.headers,json={'temporary':True}).json()['id']
        for chat in (saved,temporary):
            message=self.app.state.store.add(chat,'assistant','Fixture');run=self.app.state.tasks.create(chat,message)
            self.assertEqual(len(self.client.get('/api/chats/'+chat).json()['tasks']),1)
            result=self.client.post('/api/tasks/'+run['id']+'/cancel',headers=self.headers).json();self.assertEqual(result['state'],'stopped')
        with self.app.state.store.saved.db() as db:self.assertEqual(db.execute('SELECT count(*) FROM task_runs').fetchone()[0],1)
    def test_new_routes_require_the_ui_session_and_header(self):
        fresh=TestClient(self.app)
        for path in ('/api/memory','/api/profiles','/api/tasks/'+'a'*32):self.assertEqual(fresh.get(path).status_code,401)
        self.assertEqual(self.client.post('/api/profiles/quick',json={'model_id':'bad'}).status_code,403)
