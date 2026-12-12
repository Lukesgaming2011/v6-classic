import ast,importlib.util,json,pathlib,re,sys,tempfile,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(__import__("pathlib").Path(__file__).resolve().parents[1]))
import helpers

def load(name,path):
 spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m
E=load('helpers.project_evidence',ROOT/'helpers/project_evidence.py')
C=load('helpers.coding_workflow',ROOT/'helpers/coding_workflow.py')
P=load('coding_prompt_builder_test',ROOT/'helpers/prompt_builder.py')
class CodingWorkflow(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name)
 def tearDown(self):self.tmp.cleanup()
 def write(self,name,text):
  p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text);return p
 def test_small_standalone_prompt(self):
  registered={name:{'description':'huge unrelated text'*100,'arguments':'more text'*100} for name in ['file_management','verify_code','play_music','control_lights']}
  prompt=P.build_system_prompt(registered,mode='code',user_query='Write a Python function to count words')
  self.assertLess(len(prompt),2200);self.assertNotIn('play_music',prompt);self.assertNotIn('control_lights',prompt);self.assertNotIn('AVAILABLE TOOLS',prompt)
 def test_existing_file_gets_only_coding_tools(self):
  registered={n:{} for n in ['search_project_evidence','file_management','verify_code','control_lights','synthesize_tool']}
  prompt=C.compact_prompt(registered,'Fix app.py and run test_app.py','Prefer Python 3.12')
  for name in ['search_project_evidence','file_management','verify_code']:self.assertIn(name,prompt)
  self.assertNotIn('synthesize_tool',prompt);self.assertIn('Prefer Python 3.12',prompt)
 def test_stable_base_for_coding_tasks(self):
  self.assertTrue(C.compact_prompt({},'write a function').startswith(C.BASE));self.assertTrue(C.compact_prompt({},'Fix app.py').startswith(C.BASE))
 def test_greeting_with_emoticon_is_compact(self):self.assertLess(len(P.build_system_prompt({},user_query='Hello ^^')),400)
 def test_editing_and_testing_use_tool_loop(self):
  self.assertTrue(C.needs_tools('fix app.py'));self.assertTrue(C.needs_tools('run tests'));self.assertFalse(C.needs_tools('Write a Python function to count words'))
 def test_named_subdirectory_resolved_without_wrong_duplicate(self):
  target=self.write('src/app.py','x=1');self.write('other/app.py','x=2')
  self.assertEqual(E.named_files('fix src/app.py',self.root),[target])
 def test_function_excerpt_is_relevant(self):
  self.write('app.py','# filler\n'*700+'def target_function():\n return 7\n')
  source=E.retrieve('fix target_function in app.py',root=self.root)[0]
  self.assertIn('def target_function',source['text']);self.assertGreater(source['start_line'],600)
 def test_local_import_evidence(self):
  self.write('app.py','from utils import helper\ndef run():return helper()');self.write('utils.py','def helper():return 7')
  sources=E.retrieve('fix app.py',root=self.root)
  self.assertEqual(len(sources),2);self.assertIn('helper',sources[1]['text'])
 def test_paths_json_argument(self):
  self.write('app.py','x=1');self.assertEqual(len(E.retrieve('read',paths='["app.py"]',root=self.root)),1)
 def test_existing_write_rejected(self):
  self.write('app.py','x=1');session=C.CodingSession('fix app.py',root=self.root);called=[]
  result=session.execute('file_management',{'action':'write','path':'app.py','content':'x=2'},lambda *a:called.append(a))
  self.assertIn('Existing file',result);self.assertEqual(called,[])
 def test_uninspected_edit_rejected(self):
  self.write('app.py','x=1');session=C.CodingSession('fix code',root=self.root)
  self.assertIn('Read the file',session.execute('file_management',{'action':'edit','path':'app.py'},lambda *a:'should not run'))
 def test_external_change_requires_reread(self):
  target=self.write('app.py','x=1');session=C.CodingSession('fix app.py',root=self.root);target.write_text('x=2')
  self.assertIn('changed since inspection',session.execute('file_management',{'action':'edit','path':'app.py'},lambda *a:'should not run'))
 def test_tests_cannot_be_weakened(self):
  self.write('test_app.py','x=1');session=C.CodingSession('fix app.py using test_app.py',root=self.root)
  self.assertIn('Preserve',session.execute('file_management',{'action':'edit','path':'test_app.py'},lambda *a:'should not run'))
 def test_failed_checks_request_repair_and_stop_at_limit(self):
  session=C.CodingSession('fix code',root=self.root)
  failure=json.dumps({'syntax_checked':True,'tests_run':1,'tests_passed':False,'output':'AssertionError: 1 != 2'})
  for i in range(3):self.assertIn('check failed',session.execute('verify_code',{'path':'app.py'},lambda *a:failure))
  self.assertIn('limit reached',session.execute('verify_code',{'path':'app.py'},lambda *a:self.fail('must stop')))
 def test_syntax_only_does_not_count_as_failed_behavior(self):
  session=C.CodingSession('write code',root=self.root)
  session.execute('verify_code',{'path':'app.py'},lambda *a:json.dumps({'syntax_checked':True,'tests_run':0,'tests_passed':False}))
  self.assertEqual(session.failures,0)
 def test_changed_test_file_not_certified(self):
  test=self.write('test_app.py','x=1');session=C.CodingSession('fix app.py using test_app.py',root=self.root);test.write_text('x=2')
  self.assertIn('Test file changed',session.execute('verify_code',{'path':'app.py','test_file':'test_app.py'},lambda *a:self.fail('must not execute')))
 def test_real_test_argument_survives_parser(self):
  from helpers import tool_executor
  tool=load('verify_code_test',ROOT/'tools/verify_code.py')
  args=tool_executor.parse_tool_call('verify_code','path: app.py\ntest_file: test_app.py\ntimeout: 5',{'verify_code':{'arguments':tool.arguments}})
  self.assertEqual(args['test_file'],'test_app.py');self.assertEqual(args['timeout'],'5')
 def test_quoted_filename_with_spaces(self):
  target=self.write('My Module.py','x=1');self.assertEqual(E.named_files('fix "My Module.py"',self.root),[target])
 def test_outside_path_does_not_resolve_wrong_project_file(self):
  self.write('app.py','x=1');self.assertEqual(E.named_files(str(self.root.parent/'app.py'),self.root),[])
 def test_imported_known_api_signature_is_supplied(self):
  self.write('app.py','import json\ndef parse_text(text):return json.loads(text)')
  sources=E.retrieve('fix parse_text in app.py',root=self.root)
  self.assertTrue(any('installed Python API: json.loads'==x['origin'] for x in sources));self.assertTrue(sources[0]['origin'].endswith('app.py'))
 def test_fail_repair_retest_uses_real_tests(self):
  from tools.file_management import execute_manage_files
  from helpers.code_verification import verify
  target=self.write('app.py','def add(a,b):\n    return a-b\n')
  test=self.write('test_app.py','import unittest\nfrom app import add\nclass Add(unittest.TestCase):\n def test_add(self):self.assertEqual(add(2,3),5)\n def test_negative(self):self.assertEqual(add(-2,3),1)\n')
  original_test=test.read_bytes();session=C.CodingSession('Fix app.py using test_app.py',root=self.root)
  def runner(name,args):
   if name=='verify_code':return json.dumps(verify(args['path'],args['test_file'],root=self.root))
   copy=dict(args,path=str(target));return execute_manage_files(copy)
  failure=session.execute('verify_code',{'path':'app.py','test_file':'test_app.py'},runner)
  self.assertIn('AssertionError',failure);self.assertIn('check failed',failure)
  edited=session.execute('file_management',{'action':'edit','path':'app.py','search':'return a-b','replace':'return a+b'},runner)
  self.assertIn('Successfully edited',edited)
  success=session.execute('verify_code',{'path':'app.py','test_file':'test_app.py'},runner)
  self.assertIn('"tests_passed": true',success);self.assertIn('"tests_run": 2',success);self.assertEqual(test.read_bytes(),original_test)
 def test_do_not_rewrite_overrides_rewrite_words(self):
  self.write('app.py','x=1');session=C.CodingSession('Fix app.py. Do not rewrite the entire file.',root=self.root)
  self.assertFalse(session.allow_rewrite)
 def test_test_it_is_not_permission_to_change_tests(self):
  session=C.CodingSession('fix app.py and test it',root=self.root);self.assertFalse(session.allow_test_edit)
 def test_plain_example_does_not_overwrite_previous_project(self):
  from helpers import code_tracker
  old=self.write('app.py','original project code');previous=code_tracker.LAST_CODING_FILE
  try:
   code_tracker.LAST_CODING_FILE=str(old)
   saved=C.save_example('```python\nimport re\n\ndef count_words(text):\n    words=re.findall(r"\\w+",text)\n    return len(words)\n```','write a word counting function',self.root)
   self.assertIsNotNone(saved);self.assertEqual(old.read_text(),'original project code');self.assertTrue(pathlib.Path(saved).is_relative_to(self.root/'generated_projects'))
  finally:code_tracker.LAST_CODING_FILE=previous
 def test_explicit_custom_tool_preserved(self):
  prompt=C.compact_prompt({'custom_lookup':{'description':'Read project metadata','arguments':'query: text'}},'write code using custom_lookup')
  self.assertIn('custom_lookup',prompt);self.assertIn('query: text',prompt)
if __name__=='__main__':unittest.main()
