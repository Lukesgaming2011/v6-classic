"""Evaluator checks, not V6 training examples. No model/server/host tools needed."""
from collections import Counter
from pathlib import Path
import json
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.generalization_tasks import make_suite,strict_grade
from scripts.benchmark_generalization import BudgetModel,BudgetExceeded,semantic_diagnostic,wilson


class BenchmarkChecks(unittest.TestCase):
    def test_suite_shape_uniqueness_and_determinism(self):
        tasks=make_suite(991341,24)
        self.assertEqual(len(tasks),240)
        self.assertEqual(len({t['prompt'] for t in tasks}),240)
        self.assertEqual(set(Counter(t['category'] for t in tasks).values()),{24})
        self.assertEqual(len(Counter(t['family'] for t in tasks)),20)
        self.assertEqual(tasks,make_suite(991341,24))
        self.assertNotEqual(tasks,make_suite(991342,24))
        for task in tasks:self.assertTrue(strict_grade(json.dumps(task['expected']),task['expected'])['passed'])

    def test_grader_does_not_confuse_booleans_numbers_or_extra_output(self):
        for reply,expected in [('true',1),('1',True),('"3"',3),('```json\n3\n```',3),('3 extra',3),('{"x":1,"x":2}',{'x':2}),('NaN',float('nan')),('[1,true]',[1,1])]:
            self.assertFalse(strict_grade(reply,expected)['passed'])
        self.assertTrue(strict_grade('3.0',3)['passed'])

    def test_tolerant_diagnostic_never_scans_for_a_matching_answer(self):
        self.assertTrue(semantic_diagnostic('```json\n{"result":3}\n```',3))
        self.assertFalse(semantic_diagnostic('Maybe 3, but I choose 9.',3))
        self.assertFalse(semantic_diagnostic('```json\n3\n```\n```json\n9\n```',3))

    def test_total_budget_spans_calls(self):
        class Model:
            def create_chat_completion(self,**kwargs):
                return {'choices':[{'message':{'content':'0'}}],'usage':{'completion_tokens':kwargs['max_tokens']}}
        model=BudgetModel(Model(),42)
        model.create_chat_completion(max_tokens=400)
        model.create_chat_completion(max_tokens=400)
        self.assertEqual(model.used,512)
        with self.assertRaises(BudgetExceeded):model.create_chat_completion(max_tokens=1)

    def test_interval_boundaries(self):
        self.assertIsNone(wilson(0,0))
        lo,hi=wilson(0,200);self.assertAlmostEqual(lo,0);self.assertGreater(hi,0)
        lo,hi=wilson(200,200);self.assertLess(lo,1);self.assertAlmostEqual(hi,1)


if __name__=='__main__':unittest.main()
