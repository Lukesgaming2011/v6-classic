import asyncio
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from beta.idle_learning import IdleLearning,DEFAULTS,practice_cases
from helpers.practical_practice import FAMILIES,cases
from helpers.learning_evaluation import ensure_disjoint


class PracticalTests(unittest.TestCase):
    def test_fresh_reproducible_disjoint_balanced_cases(self):
        a=practice_cases(120);b=practice_cases(120);self.assertEqual(a,b)
        self.assertEqual(len(a['train']),4);self.assertEqual(len(a['validation']),12);ensure_disjoint(a)
        self.assertEqual({c['family'] for c in a['train']},set(FAMILIES[:4]))
        for family in FAMILIES[:4]:self.assertEqual(sum(c['family']==family for c in a['validation']),3)
        self.assertTrue({c['prompt'] for c in a['validation']}.isdisjoint(c['prompt'] for c in practice_cases(121)['validation']))

    def test_repaired_calls_are_data_not_executable_sandbox_calls(self):
        for item in cases(321,'tool-recovery',10):
            self.assertNotIn('tool',item['expected']);self.assertIn('repaired_call',item['expected'])
            self.assertEqual(item['expected']['repaired_call']['tool'],'media_menu')

    def test_failure_focus_stores_categories_without_private_data(self):
        with tempfile.TemporaryDirectory() as temp:
            learner=IdleLearning(temp,SimpleNamespace(model={'id':'test'}))
            run=dict(events=[dict(kind='tool_failed',tool='media_menu',arguments={'secret':'PRIVATE'},label='PRIVATE'),dict(kind='tool_failed',tool='calculate'),dict(kind='tool_finished',tool='file_management')])
            learner.observe_outcome(run)
            saved=(learner.root/'needs.json').read_text();self.assertNotIn('PRIVATE',saved)
            self.assertEqual(learner.focus_families()[:2],['playback-evidence','arithmetic-verification'])


class ResumeTests(unittest.IsolatedAsyncioTestCase):
    async def test_interrupted_checks_resume_without_retraining_or_validation_leak(self):
        with tempfile.TemporaryDirectory() as temp:
            engine=SimpleNamespace(model={'id':'fixture'},url='',headers={})
            learner=IdleLearning(temp,engine);learner.settings=dict(DEFAULTS,enabled=True)
            learner.explore=AsyncMock(return_value='Verified sandbox observations')
            first=[]
            async def interrupted(case,context='',training=False):
                if first:raise asyncio.CancelledError()
                first.append(case['prompt']);return json.dumps(case['expected'])
            learner.answer=interrupted
            with self.assertRaises(asyncio.CancelledError):await learner.cycle()
            self.assertEqual(len(learner.read('pending.json',{})['examples']),1)
            self.assertEqual(learner.experience.counts(),{})
            old_id=learner.reports[-1]['id']
            resumed=IdleLearning(temp,engine);resumed.settings=dict(DEFAULTS,enabled=True)
            resumed.explore=AsyncMock(return_value='Should not execute');resumed.respond=AsyncMock(return_value='Validate JSON and verify arithmetic using tools before claiming completion.')
            seen=[]
            async def answer(case,context='',training=False):
                seen.append((case['prompt'],training));return json.dumps(case['expected']) if training or 'Validate JSON' in context else 'null'
            resumed.answer=answer
            await resumed.cycle()
            self.assertFalse(any(prompt==first[0] and training for prompt,training in seen))
            resumed.explore.assert_not_called()
            report=resumed.reports[-1];self.assertEqual(report['id'],old_id);self.assertTrue(report['promoted'])
            self.assertEqual(len(report['rows']),12);self.assertEqual(len({(r['id'],r['condition']) for r in report['rows']}),12)
            self.assertEqual(resumed.read('pending.json',{}),{})
            self.assertEqual(resumed.experience.counts(),{'verified':1})
            self.assertEqual(len(resumed.reports),1)


if __name__=='__main__':unittest.main()
