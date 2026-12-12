import ast,importlib.util,pathlib,sys,tempfile,time,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('media_client_test',ROOT/'helpers/media_worker_client.py');M=importlib.util.module_from_spec(spec);spec.loader.exec_module(M)
FAKE='''import json,os,sys,time
count=0
for line in sys.stdin:
 request=json.loads(line);count+=1
 with open('calls.txt','a') as f:f.write(request['action']+'\\n')
 if request['action']=='crash':os._exit(77)
 if request['action']=='hang':time.sleep(10)
 if request['action']=='malformed':print('not json',flush=True);continue
 value={'active':True,'status':'Playing','title':str(count),'artist':'Fixture'} if request['action'] in ('status','now_playing','session_control') else 'Executed '+request['action']
 print(json.dumps({'ok':True,'result':value}),flush=True)
'''
class Isolation(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.temp.name);(self.root/'helpers').mkdir();(self.root/'helpers/media_worker.py').write_text(FAKE)
  self.client=M.MediaWorkerClient(self.root,timeout=.5)
 def tearDown(self):self.client.close();self.temp.cleanup()
 def test_native_worker_exit_does_not_kill_caller_or_repeat_action(self):
  result=self.client.request('crash');self.assertIn('outcome is unknown',result);self.assertIsNone(self.client.process)
  self.assertEqual((self.root/'calls.txt').read_text().splitlines(),['crash']);self.assertTrue(self.client.request('status')['active'])
 def test_timeout_is_bounded_and_no_auto_retry(self):
  start=time.monotonic();result=self.client.request('hang');self.assertLess(time.monotonic()-start,3);self.assertIn('timed out',result);self.assertIsNone(self.client.process);self.assertEqual((self.root/'calls.txt').read_text().splitlines(),['hang'])
 def test_status_cache_and_persistent_worker(self):
  first=self.client.request('status');pid=self.client.process.pid;second=self.client.request('status');self.assertEqual(first,second)
  self.client.cache_until=0;third=self.client.request('status');self.assertNotEqual(first['title'],third['title']);self.assertEqual(pid,self.client.process.pid)
 def test_action_invalidates_cached_status(self):
  self.client.request('status');self.client.request('mock_action');self.assertEqual(self.client.request('status')['title'],'3')
 def test_supersonic_and_all_session_caches_do_not_overlap(self):
  one=self.client.request('status');two=self.client.request('now_playing');self.assertNotEqual(one['title'],two['title'])
  self.assertEqual(two,self.client.request('now_playing'))
 def test_session_control_accepts_structured_result_and_invalidates_cache(self):
  self.client.request('now_playing');result=self.client.request('session_control',{'action':'pause','session_id':'fixture'})
  self.assertIsInstance(result,dict);self.assertEqual(self.client.request('now_playing')['title'],'3')
 def test_malformed_response_fails_closed(self):self.assertIn('Error:',self.client.request('malformed'));self.assertIsNone(self.client.process)
 def test_circuit_stops_after_three_failures(self):
  for _ in range(3):self.client.request('crash')
  self.assertIn('disabled',self.client.request('status')['error']);self.assertEqual(len((self.root/'calls.txt').read_text().splitlines()),3)
 def test_public_functions_only_delegate_to_worker(self):
  tree=ast.parse((ROOT/'helpers/supersonic_controller.py').read_text(encoding='utf-8-sig'))
  for name in ('get_media_status','execute_action'):
   node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
   self.assertNotIn('asyncio.run',ast.unparse(node));self.assertIn('helpers.media_worker_client',ast.unparse(node));self.assertNotIn('_send_media_key',ast.unparse(node))
if __name__=='__main__':unittest.main()
