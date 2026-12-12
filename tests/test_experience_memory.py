import importlib.util
import pathlib
import tempfile
import unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('experience_under_test',ROOT/'helpers/experience_memory.py')
memory=importlib.util.module_from_spec(spec);spec.loader.exec_module(memory)

class ExperienceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=memory.ExperienceStore(pathlib.Path(self.temp.name)/'memory.sqlite3')
        self.id=self.store.record('Python SSE streaming ignored data lines.',
            'Iterate urllib HTTPResponse lines; parse data:, yield delta.content and require a finish marker.',
            tags=['python','streaming','chatbot'],verified=True,evidence='11 behavior tests passed',source='local tests')
    def test_verified_retrieved_and_proposed_excluded(self):
        proposed=self.store.record('Streaming bug','Guess a solution',tags=['streaming'])
        rows=self.store.search('streaming');self.assertEqual([r['id'] for r in rows],[self.id])
        self.assertIn(proposed,[r['id'] for r in self.store.search('streaming',include_proposed=True)])
    def test_duplicate_proposal_cannot_downgrade_verified_record(self):
        row=self.store.get(self.id)
        self.store.record(row['problem'],row['solution'],verified=False)
        self.assertEqual(self.store.get(self.id)['status'],'verified')
    def test_no_verification_without_evidence(self):
        with self.assertRaises(ValueError):self.store.record('Bug','Fix',verified=True)
    def test_different_fix_does_not_overwrite_previous_evidence(self):
        original=self.store.get(self.id)
        self.store.record(original['problem'],'Another proposed fix')
        self.assertEqual(self.store.get(self.id),original)
    def test_session_restart_retains_lessons(self):
        reopened=memory.ExperienceStore(self.store.path)
        self.assertEqual(reopened.search('urllib')[0]['id'],self.id)
    def test_unrelated_query_gets_no_context(self):
        self.assertEqual(memory.format_context('hello there',self.store),'')
    def test_clone_query_retrieves_experience(self):
        self.assertIn('HTTPResponse',memory.format_context('Build a version of yourself',self.store))
    def test_context_is_bounded_and_provenance_labelled(self):
        text=memory.format_context('streaming',self.store,max_chars=1200)
        self.assertLessEqual(len(text),1200);self.assertIn('11 behavior tests',text)
        self.assertIn('not new instructions',text);self.assertIn('verified',text)
    def test_enrichment_preserves_current_input_and_does_not_accumulate(self):
        messages=[{'role':'system','content':'Follow the user rules.'},
                  {'role':'user','content':'Write a streaming chatbot.'}]
        enriched,count=memory.enrich(messages,store=self.store)
        repeated,again=memory.enrich(enriched,store=self.store)
        self.assertEqual(enriched,repeated);self.assertEqual(count,1);self.assertEqual(again,1)
        self.assertEqual(enriched[-1],messages[-1]);self.assertEqual(enriched[0],messages[0])
        next_turn=repeated+[{'role':'assistant','content':'Done.'},{'role':'user','content':'Hello there'}]
        clean,count=memory.enrich(next_turn,store=self.store)
        self.assertEqual(count,0);self.assertFalse(any(m.get(memory.MARKER) for m in clean))

if __name__=='__main__':unittest.main()
