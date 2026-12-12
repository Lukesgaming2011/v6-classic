import ast,importlib.util,json,pathlib,sys,tempfile,types,unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(__import__("pathlib").Path(__file__).resolve().parents[1]))
def load(name,path):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);sys.modules[name]=m;s.loader.exec_module(m);return m
S=load('helpers.candidate_search',ROOT/'helpers/candidate_search.py')
C=load('candidate_coding_workflow',ROOT/'helpers/coding_workflow.py')
class Search(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name)
  (self.root/'app.py').write_text('def add(a,b):\n return a-b\n')
  (self.root/'test_app.py').write_text('import unittest\nfrom app import add\nclass Tests(unittest.TestCase):\n def test_positive(self):self.assertEqual(add(2,3),5)\n def test_negative(self):self.assertEqual(add(-2,3),1)\n')
 def tearDown(self):self.tmp.cleanup()
 def run_candidates(self,values,**kw):return S.evaluate('app.py','test_app.py',values,root=self.root,**kw)
 def test_real_fail_then_pass_preserves_originals(self):
  r=self.run_candidates(['def add(a,b):\n return a-b\n','def add(a,b):\n return a+b\n'])
  self.assertEqual(r['selected_candidate'],1);self.assertFalse(r['trials'][0]['tests_passed']);self.assertTrue(r['trials'][1]['tests_passed']);self.assertTrue(r['originals_unchanged']);self.assertFalse(r['applied']);self.assertEqual(r['trials'][1]['checks'][0]['tests_run'],2)
  self.assertIn('return a-b',(self.root/'app.py').read_text());self.assertTrue(pathlib.Path(r['report_path']).is_file())
 def test_syntax_cascade_does_not_execute(self):
  with patch.object(S,'verify',side_effect=AssertionError('Must not run')):r=self.run_candidates(['def broken('])
  self.assertEqual(r['trials'][0]['stage'],'syntax');self.assertIsNone(r['selected_candidate'])
 def test_ast_duplicate_avoids_second_test(self):
  r=self.run_candidates(['def add(a,b):\n return a+b\n','# other formatting\ndef add(a, b):\n    return a + b\n'])
  self.assertEqual(r['trials'][1]['stage'],'duplicate');self.assertEqual(r['trials'][1]['duplicate_of'],0)
 def test_zero_tests_not_verified(self):
  (self.root/'test_app.py').write_text('from app import add\n')
  r=self.run_candidates(['def add(a,b):\n return a+b\n']);self.assertIsNone(r['selected_candidate']);self.assertEqual(r['trials'][0]['checks'][0]['tests_run'],0)
 def test_failed_smoke_skips_full_tests(self):
  (self.root/'test_smoke.py').write_text('import unittest\nfrom app import add\nclass Tests(unittest.TestCase):\n def test_smoke(self):self.assertEqual(add(2,3),5)\n')
  r=self.run_candidates(['def add(a,b):\n return a-b\n'],smoke_file='test_smoke.py');self.assertEqual(len(r['trials'][0]['checks']),1);self.assertTrue(r['trials'][0]['checks'][0]['check_source'].endswith('test_smoke.py'))
 def test_bound_and_outside_paths(self):
  with self.assertRaises(ValueError):self.run_candidates(['x=1']*4)
  with self.assertRaises(ValueError):S.evaluate('../outside.py','test_app.py',['x=1'],root=self.root)
 def test_original_changes_invalidate_pass(self):
  def fake(*a,**kw):
   (self.root/'test_app.py').write_text('changed');return {'tests_passed':True,'tests_run':2}
  with patch.object(S,'verify',side_effect=fake):r=self.run_candidates(['def add(a,b):\n return a+b\n'])
  self.assertFalse(r['originals_unchanged']);self.assertIsNone(r['selected_candidate']);self.assertFalse(r['trials'][0]['tests_passed'])
 def test_copied_test_mutation_rejected(self):
  def fake(path,test,*a,**kw):
   pathlib.Path(test).write_text('changed');return {'tests_passed':True,'tests_run':2}
  with patch.object(S,'verify',side_effect=fake):r=self.run_candidates(['def add(a,b):\n return a+b\n'])
  self.assertFalse(r['trials'][0]['tests_passed']);self.assertIsNone(r['selected_candidate'])
 def test_unsupported_test_import_rejected(self):
  (self.root/'test_app.py').write_text('import unittest\n')
  with self.assertRaises(ValueError):self.run_candidates(['x=1'])
 def test_simple_prompt_has_no_deep_overhead(self):
  p=C.compact_prompt({'evaluate_candidates':{}},'write a Python function');self.assertNotIn('AVAILABLE TOOLS',p)
 def test_deep_prompt_selects_tool(self):
  p=C.compact_prompt({'evaluate_candidates':{},'file_management':{},'verify_code':{}},'Compare solutions for app.py using test_app.py');self.assertIn('evaluate_candidates:',p)
 def test_session_rejects_substitute_tests_and_caps_search(self):
  session=C.CodingSession('deep coding app.py using test_app.py',root=self.root)
  args={'path':'app.py','test_file':'test_app.py','candidates':['x=1','x=2','x=3']};runner=lambda *a:'checked'
  self.assertEqual(session.execute('evaluate_candidates',args,runner),'checked');self.assertIn('budget',session.execute('evaluate_candidates',args,runner))
  session=C.CodingSession('deep coding app.py',root=self.root);self.assertIn('Explicitly name',session.execute('evaluate_candidates',args,runner))
 def test_session_pins_named_tests(self):
  session=C.CodingSession('deep coding app.py using test_app.py',root=self.root);(self.root/'test_app.py').write_text('changed')
  self.assertIn('changed',session.execute('evaluate_candidates',{'path':'app.py','test_file':'test_app.py','candidates':['x=1']},lambda *a:'bad'))
 def test_native_json_tool_format_roundtrip(self):
  from helpers.tool_executor import find_and_execute_tool_calls
  args={'path':'app.py','test_file':'test_app.py','candidates':['def f():\n return {"a":1}\n']}
  parsed=find_and_execute_tool_calls('<<TOOL:evaluate_candidates>>\n'+json.dumps(args)+'\n<<END_TOOL>>',{'evaluate_candidates':{}})
  self.assertEqual(parsed,[('evaluate_candidates',args)])
 def test_history_uses_exact_test_and_candidate_hashes(self):
  r=self.run_candidates(['def add(a,b):\n return a+b\n']);h=S.history('app.py','test_app.py',root=self.root)
  self.assertEqual(len(h['historical_candidates']),1)
  pathlib.Path(r['trials'][0]['candidate_path']).write_text('changed');self.assertEqual(S.history('app.py','test_app.py',root=self.root)['historical_candidates'],[])
 def test_history_rejects_changed_inputs(self):
  self.run_candidates(['def add(a,b):\n return a+b\n']);(self.root/'test_app.py').write_text('changed')
  self.assertEqual(S.history('app.py','test_app.py',root=self.root)['historical_candidates'],[])
 def test_requested_two_candidates_enforced(self):
  session=C.CodingSession('compare two genuinely different candidate implementations in app.py using test_app.py',root=self.root)
  args={'path':'app.py','test_file':'test_app.py','candidates':['x=1']}
  self.assertIn('requested 2',session.execute('evaluate_candidates',args,lambda *a:'bad'));self.assertEqual(session.candidate_count,0)
 def test_compact_summary_keeps_full_report(self):
  tool=load('candidate_evaluation_tool',ROOT/'tools/evaluate_candidates.py');r=self.run_candidates(['def add(a,b):\n return a-b\n','def add(a,b):\n return a+b\n'])
  brief=tool.summary(r);self.assertLess(len(json.dumps(brief)),3000);self.assertEqual(brief['selected_candidate'],1)
  full=json.loads(pathlib.Path(r['report_path']).read_text());self.assertIn('output',full['trials'][0]['checks'][0]);self.assertFalse(brief['trials'][0]['checks'][0]['tests_passed'])
 def test_cli_edit_then_verify_dependency_order_and_single_observation(self):
  tree=ast.parse((ROOT/'Gemma 4 multimodel.py').read_text(encoding='utf-8-sig'));node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='execute_tools_concurrently')
  calls=[];executor=types.SimpleNamespace(is_read_only_tool_call=lambda n,a,r:n=='verify_code',get_spinner_status_message=lambda *a:'test')
  env={'tool_executor':executor,'registered_tools':{},'cap_tool_output':lambda r,**k:r,'execute_tool':lambda n,a:calls.append(n) or 'unique-result-'+n,'COLOR_CYAN':'','COLOR_RESET':'','COLOR_GREEN':''}
  exec(compile(ast.Module(body=[node],type_ignores=[]),'trusted coding tool scheduler','exec'),env)
  session=types.SimpleNamespace(execute=lambda n,a,runner:runner(n,a))
  observation,_=env['execute_tools_concurrently']([('file_management',{'action':'edit'}),('verify_code',{})],False,verbose=True,coding_session=session)
  self.assertEqual(calls,['file_management','verify_code']);self.assertEqual(observation.count('unique-result-verify_code'),1)
if __name__=='__main__':unittest.main()
