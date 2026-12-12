import importlib.util, io, json, pathlib, tempfile, unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
STAGE=pathlib.Path(__file__).resolve().parents[1]
def module(name):
 spec=importlib.util.spec_from_file_location(name,STAGE/'helpers'/f'{name}.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
evidence=module('project_evidence');verify=module('code_verification');mtp=module('mtp_backend')
class Workflow(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name)
 def tearDown(self):self.tmp.cleanup()
 def write(self,name,text):
  p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text);return p
 def test_named_file_is_cited_and_credential_redacted(self):
  self.write('sample.py','api_key = "fake"\nsettings = {"api_key": "private-value"}\ndef f():return 1\n')
  result=evidence.retrieve('explain sample.py',root=self.root)
  self.assertEqual(len(result),1);self.assertNotIn('fake',result[0]['text']);self.assertNotIn('private-value',result[0]['text']);self.assertIn('file_sha256',result[0])
 def test_metadata_is_not_the_retrieval_query(self):
  messages=[{'role':'user','content':'[System Metadata - V6 ctx and backend]\n[Directive]\n\nHello'}]
  self.assertEqual(evidence.latest_query(messages),'Hello')
 def test_no_generic_project_dump(self):
  self.write('sample.py','def f():return 1');self.assertEqual(evidence.retrieve('write some Python',root=self.root),[])
 def test_root_containment(self):
  with self.assertRaises(ValueError):evidence.read_source('../outside.py',self.root)
 def test_excluded_data(self):
  self.write('data/private.py','secret')
  with self.assertRaises(ValueError):evidence.read_source('data/private.py',self.root)
 def test_config_whitelist(self):
  self.write('config.json',json.dumps({'system':{'context_tokens':16384,'api_key':'fake'},'mtp_backend':{'enabled':True,'secret':'fake'}}))
  result=evidence.retrieve('V6 context and MTP settings',root=self.root)
  self.assertIn('16384',result[0]['text']);self.assertNotIn('fake',result[0]['text'])
 def test_real_python_signature(self):self.assertIn('timeout',evidence.retrieve('urllib.request.urlopen')[0]['text'])
 def test_syntax_is_not_behavior(self):
  self.write('sample.py','def f():return 1');r=verify.verify('sample.py',root=self.root)
  self.assertTrue(r['syntax_checked']);self.assertFalse(r['behavior_tested'])
 def test_invalid_syntax(self):
  self.write('sample.py','def');self.assertFalse(verify.verify('sample.py',root=self.root)['syntax_checked'])
 def test_zero_tests_not_verified(self):
  self.write('sample.py','x=1');self.write('test_sample.py','import unittest')
  r=verify.verify('sample.py','test_sample.py',root=self.root);self.assertFalse(r['tests_passed']);self.assertEqual(r['tests_run'],0)
 def test_real_tests_run(self):
  self.write('sample.py','def f():return 1')
  self.write('test_sample.py','import unittest\nimport sample\nclass T(unittest.TestCase):\n def test_result(self):self.assertEqual(sample.f(),1)')
  r=verify.verify('sample.py','test_sample.py',root=self.root);self.assertTrue(r['tests_passed']);self.assertEqual(r['tests_run'],1)
 def test_failed_tests(self):
  self.write('sample.py','def f():return 1')
  self.write('test_sample.py','import unittest\nimport sample\nclass T(unittest.TestCase):\n def test_result(self):self.assertEqual(sample.f(),2)')
  self.assertFalse(verify.verify('sample.py','test_sample.py',root=self.root)['tests_passed'])
 def test_timeout(self):
  self.write('sample.py','x=1');self.write('test_sample.py','import time;time.sleep(3)')
  self.assertIn('timed out',verify.verify('sample.py','test_sample.py',timeout=1,root=self.root)['error'])
 def test_sse_truncation_detected(self):
  transport=mtp.HttpTransport('http://unused')
  with patch.object(transport,'open',return_value=io.BytesIO(b'data: {"choices":[{"delta":{"content":"partial"},"finish_reason":null}]}\n')):
   with self.assertRaises(mtp.BackendUnavailable):list(transport.stream({}))
 def test_sse_valid_finished(self):
  transport=mtp.HttpTransport('http://unused')
  raw=b'data: {"choices":[{"delta":{"content":"answer"},"finish_reason":null}]}\ndata: {"choices":[{"delta":{},"finish_reason":"stop"}]}\ndata: [DONE]\n'
  with patch.object(transport,'open',return_value=io.BytesIO(raw)):self.assertEqual(len(list(transport.stream({}))),2)
 def test_done_without_finish_rejected(self):
  transport=mtp.HttpTransport('http://unused')
  with patch.object(transport,'open',return_value=io.BytesIO(b'data: [DONE]\n')):
   with self.assertRaises(mtp.BackendUnavailable):list(transport.stream({}))
class CodingWorkerFallback(unittest.TestCase):
 def test_partial_code_discarded_before_save(self):
  import ast, threading
  from typing import List,Dict,Callable
  tree=ast.parse((STAGE/'helpers/project_copilot.py').read_text(encoding='utf-8'))
  method=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='launch_coding_task')
  namespace={'threading':threading,'List':List,'Dict':Dict,'Callable':Callable}
  exec(compile(ast.Module(body=[method],type_ignores=[]),'trusted_worker','exec'),namespace)
  from helpers.mtp_backend import MtpStreamInterrupted
  class Board:
   goal_description='';completed=None
   def is_active(self):return False
   def start_project(self,goal):return 'test'
   def update_step(self,*args,**kw):pass
   def mark_completed(self,reply):self.completed=reply
   def mark_failed(self,err):raise AssertionError(err)
   def record_file_touch(self,path):pass
  class Model:
   calls=0
   def create_chat_completion(self,**kwargs):
    self.calls+=1
    if self.calls==1:
     yield {'choices':[{'delta':{'content':'BAD PARTIAL CODE'}}]}
     raise MtpStreamInterrupted()
    yield {'choices':[{'delta':{'content':'COMPLETE RETRIED CODE'}}]}
  class Worker:pass
  w=Worker();w._lock=threading.Lock();w._stop_event=threading.Event();w.board=Board();w.llm=Model()
  saved=[];completed=[]
  namespace['launch_coding_task'](w,'write code',[{'role':'user','content':'test'}],save_fn=lambda reply,*a,**kw:saved.append(reply),on_complete=lambda reply,path:completed.append(reply))
  w._worker_thread.join(5)
  self.assertFalse(w._worker_thread.is_alive());self.assertEqual(saved,['COMPLETE RETRIED CODE']);self.assertEqual(completed,saved);self.assertEqual(w.llm.calls,2)

class ToolRouting(unittest.TestCase):
 def test_verification_and_evidence_advertised(self):
  import ast,re
  from types import SimpleNamespace
  tree=ast.parse((STAGE/'helpers/intent_router.py').read_text(encoding='utf-8'))
  functions=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('filter_relevant_tools','is_coding_query')]
  ns={'re':re,'MANDATORY_CORE_TOOLS':set(),'vector_memory':SimpleNamespace(get_text_embedding=lambda x:[1],cosine_similarity=lambda a,b:0),'get_tool_embedding':lambda *args:[1]}
  exec(compile(ast.Module(body=functions,type_ignores=[]),'trusted_router','exec'),ns)
  tools={'verify_code':{},'search_project_evidence':{},'unrelated':{}}
  selected=ns['filter_relevant_tools']('Verify Python code using the V6 source',tools,top_k=0)
  self.assertEqual(set(selected),{'verify_code','search_project_evidence'})
  self.assertEqual(ns['filter_relevant_tools']('Hello',tools,top_k=0),{})

if __name__=='__main__':unittest.main()
