import tempfile
from pathlib import Path
import unittest
from helpers.learning_evaluation import ensure_disjoint, paired_summary, validation_gate, answer_diagnostics
from helpers.experience_memory import ExperienceStore, format_context, enrich
from scripts.evaluate_experience_learning import make_splits


def rows(wins=2, losses=0, total=8):
    result=[]
    for i in range(total):
        result.extend([dict(id=str(i), condition='baseline', passed=i >= wins),
                       dict(id=str(i), condition='learned', passed=not wins <= i < wins+losses)])
    return result


class LearningEvaluationTests(unittest.TestCase):
    def test_format_diagnostic_does_not_replace_strict_answers_or_extract_prose(self):
        self.assertEqual(answer_diagnostics('```json\n{"result":7}\n```',7),
                         {'strict_passed':False,'value_passed':True})
        for reply in ('The answer is 7.','{"a":7,"b":8}','true','{"answer":7,"answer":8}'):
            self.assertFalse(answer_diagnostics(reply,7)['value_passed'])
    def test_gate_requires_real_gains_without_regressions(self):
        self.assertTrue(validation_gate(rows())['accepted'])
        self.assertFalse(validation_gate(rows(wins=0))['accepted'])
        self.assertFalse(validation_gate(rows(losses=1))['accepted'])
        self.assertFalse(validation_gate(rows(total=4))['accepted'])
        bad=rows(); bad[0]['error']='request failed'
        self.assertFalse(validation_gate(bad)['accepted'])

    def test_incomplete_or_duplicate_comparison_is_rejected(self):
        for invalid in ([], rows()[:-1], rows()+rows()[:1]):
            with self.assertRaises(ValueError): paired_summary(invalid)

    def test_split_generation_and_overlap_rejection(self):
        splits=make_splits(1234)
        self.assertEqual({k:len(v) for k,v in splits.items()},dict(train=4, validation=8, test=12))
        ensure_disjoint(splits)
        with self.assertRaises(ValueError): ensure_disjoint({'train':splits['train'],'test':splits['train']})

    def test_candidate_opt_in_never_reaches_normal_inference(self):
        with tempfile.TemporaryDirectory() as folder:
            store=ExperienceStore(Path(folder)/'experience.sqlite3')
            store.record('stack operations','Track the entire state after each operation.')
            self.assertEqual(format_context('stack operations',store),'')
            self.assertIn('unverified',format_context('stack operations',store,include_proposed=True))
            original=[dict(role='user',content='stack operations')]
            self.assertEqual(enrich(original,store=store),(original,0))


if __name__ == '__main__': unittest.main()
