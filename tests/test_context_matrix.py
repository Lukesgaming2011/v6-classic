import importlib.util
import json
import pathlib
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parents[1]
def load(path):
    spec=importlib.util.spec_from_file_location('matrix_test_'+pathlib.Path(path).stem,ROOT/path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

class Model:
    chat_handler=None
    def n_ctx(self):return 16384
    def count_chat_tokens(self,messages):return 16+sum(len(str(m.get('content','')))+8 for m in messages)

class MatrixTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.context=load('helpers/context_manager.py')
        with patch.dict(sys.modules,{'helpers':types.SimpleNamespace(context_manager=self.context)}):
            self.matrix=load('helpers/context_matrix.py')
        self.store=self.matrix.ArchiveStore(pathlib.Path(self.temp.name)/'archive.sqlite3')
        self.model=Model();self.cfg=dict(self.matrix.DEFAULTS,semantic_summary=False)
        self.old=('Goal: Build the local assistant.\n'
                  'Must keep FP16 cache and all 16 video frames.\n'
                  'Decision: Use a 16384-token context window.\n'
                  +('Background filler with ordinary unimportant details. '*250)
                  +'\nPrecise recovery label is AMBER-9186.\nNext: verify audio.\n')
        self.messages=[{'role':'system','content':'Permanent instruction: preserve user constraints.'},
                       {'role':'user','content':self.old},
                       {'role':'assistant','content':'Reported test success, not independently verified.'},
                       {'role':'user','content':'Continue the implementation.'}]

    def fit(self,messages,**kwargs):
        return self.matrix.fit_context(messages,14208,self.model,store=self.store,config=self.cfg,**kwargs)

    def state(self,messages):return self.matrix.strip_matrices(messages,self.store)[1]

    def test_pressure_archives_complete_turns_and_fits_matrix(self):
        fitted,excluded,stats=self.fit(self.messages)
        state=self.state(fitted)
        self.assertEqual(excluded,self.messages[1:3])
        self.assertEqual(stats['compacted_messages'],2)
        self.assertLessEqual(self.context.count_prompt_tokens(fitted,self.model),14208)
        self.assertEqual(fitted[0],self.messages[0])
        self.assertTrue(fitted[-1]['content'].endswith(self.messages[-1]['content']))
        user_rows=[row for row in state['rows'] if row['origin']=='user']
        self.assertTrue(any('FP16' in row['evidence'] for row in user_rows))
        self.assertTrue(any('16384' in row['evidence'] for row in user_rows))
        source=next(row['source_id'] for row in user_rows)
        self.assertEqual(self.store.read(source,state['session_id'])['content'],self.old)

    def test_later_question_retrieves_exact_deep_detail(self):
        fitted,_,_=self.fit(self.messages)
        fitted+=[{'role':'assistant','content':'Continuing.'},{'role':'user','content':'What was the precise recovery label?'}]
        fitted,_,stats=self.fit(fitted)
        self.assertGreater(stats['retrieved_sources'],0)
        self.assertIn('AMBER-9186',fitted[-1]['content'])
        self.assertEqual(sum(m['content'].count(self.matrix.BEGIN) for m in fitted if isinstance(m['content'],str)),1)

    def test_repeated_compaction_preserves_prior_sources_and_constraints(self):
        fitted,_,_=self.fit(self.messages);session=self.state(fitted)['session_id']
        fitted+=[{'role':'assistant','content':'Next result. '+('additional filler '*720)},
                 {'role':'user','content':'Continue, keeping FP16 and 16384 tokens.'}]
        fitted,_,_=self.fit(fitted)
        self.assertEqual(self.state(fitted)['session_id'],session)
        self.assertIn('FP16',fitted[-1]['content'])
        self.assertTrue(self.store.search(session,'AMBER recovery'))

    def test_archives_are_session_scoped(self):
        fitted,_,_=self.fit(self.messages);state=self.state(fitted)
        row=state['rows'][0]
        self.assertIsNone(self.store.read(row['source_id'],'other-session'))
        self.assertFalse(self.store.search('other-session','AMBER'))

    def test_expanded_retrieval_preserves_eight_sources_within_budget(self):
        sources = self.store.archive('expanded', [
            {'role': 'user', 'content': f'Fact: lighthouse reference number {i} must be retained.'}
            for i in range(8)])
        rows = [{'category': 'fact', 'evidence': s['text'], 'source_id': s['source_id'],
                 'origin': 'user', 'turn_order': s['turn_order']} for s in sources]
        matrix_id = self.store.save_matrix('expanded', rows)
        messages = self.matrix.inject([{'role': 'system', 'content': 'Use archived evidence.'},
                                       {'role': 'user', 'content': 'Recall every lighthouse reference.'}],
                                      {'session_id': 'expanded', 'matrix_id': matrix_id})
        cfg = dict(self.cfg, retrieval_sources=8, retrieval_tokens=1536)
        fitted, _, stats = self.matrix.fit_context(messages, 14208, self.model,
                                                   store=self.store, config=cfg)
        self.assertEqual(stats['retrieved_sources'], 8)
        self.assertLessEqual(self.context.count_prompt_tokens(fitted, self.model), 14208)

    def test_archive_survives_process_store_recreation(self):
        fitted,_,_=self.fit(self.messages);state=self.state(fitted)
        reopened=self.matrix.ArchiveStore(self.store.path)
        self.assertEqual(reopened.matrix(state['matrix_id'],state['session_id']),state['rows'])

    def test_search_anchors_on_deep_rare_identifier(self):
        text='\n'.join(f'Inventory item{i:04d} checksum VALUE-{i:04d}.' for i in range(300))
        self.store.archive('inventory-session',[{'role':'user','content':text}])
        found=self.store.search('inventory-session','What was inventory checksum for item0173?')
        self.assertTrue(found)
        self.assertIn('VALUE-0173',found[0]['evidence'])

    def test_summary_hallucination_rejected_and_handler_restored(self):
        source={'source_id':'real','role':'user','text':'Keep FP16 precision.'}
        original_handler=object();self.model.chat_handler=original_handler
        # Native-media handler is absent for these plain summary messages.
        def complete(**kwargs):
            return {'choices':[{'message':{'content':json.dumps({'rows':[
                {'category':'constraint','source_id':'real','evidence':'Use Q2 precision.'}],
                'ids':[0,0,-1,999,True,'0']})}}]}
        rows=self.matrix.semantic_rows([source],complete,self.model)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['evidence'],source['text'])
        self.assertIs(self.model.chat_handler,original_handler)

    def test_broken_model_summary_falls_back_to_grounded_rows(self):
        self.cfg['semantic_summary']=True
        def fail(**kwargs):raise RuntimeError('summary failed')
        fitted,_,stats=self.fit(self.messages,raw_completion=fail)
        self.assertEqual(stats['summary_method'],'extractive matrix')
        self.assertIn('FP16',fitted[-1]['content'])

    def test_latest_oversized_request_not_summarized(self):
        with self.assertRaises(self.context.ContextWindowError):
            self.fit([self.messages[0],{'role':'user','content':'x'*16000}])

    def test_attachment_payload_is_archived_unchanged(self):
        self.model.chat_handler=types.SimpleNamespace(count_prompt_tokens=lambda llm,msgs:llm.count_chat_tokens(msgs))
        attached={'role':'user','content':[{'type':'image_url','image_url':{'url':'data:image/png;base64,ORIGINAL_BYTES'}},
                                          {'type':'text','text':self.old}]}
        fitted,_,_=self.fit([self.messages[0],attached,{'role':'user','content':'Continue.'}])
        state=self.state(fitted);source=state['rows'][0]['source_id']
        self.assertEqual(self.store.read(source,state['session_id']),attached)

    def test_archive_failure_does_not_modify_callers_messages(self):
        before=json.dumps(self.messages)
        with patch.object(self.store,'archive',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):self.fit(self.messages)
        self.assertEqual(json.dumps(self.messages),before)

    def test_second_selector_only_receives_newly_archived_turns(self):
        self.cfg['semantic_summary']=True
        seen=[]
        def complete(**kwargs):
            seen.append(json.loads(kwargs['messages'][1]['content']))
            return {'choices':[{'message':{'content':'{"ids":[0]}'}}]}
        fitted,_,_=self.fit(self.messages,raw_completion=complete)
        fitted += [{'role':'assistant','content':'New phase notes. '+('fresh filler '*1200)},
                   {'role':'user','content':'Continue next phase.'}]
        fitted,_,_=self.fit(fitted,raw_completion=complete)
        self.assertEqual(len(seen),2)
        self.assertTrue(any('FP16' in row['evidence'] for row in seen[0]))
        self.assertFalse(any('AMBER-9186' in row['evidence'] or '16384' in row['evidence'] for row in seen[1]))
        self.assertTrue(any('FP16' in row['evidence'] for row in self.state(fitted)['rows']))

if __name__=='__main__':unittest.main()
