import asyncio
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import AsyncMock,patch
from types import SimpleNamespace

from beta.idle_learning import IdleLearning,DEFAULTS,practice_cases


class IdleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.engine=SimpleNamespace(url='http://127.0.0.1:12345',headers={},model={'id':'fixture'},status=AsyncMock(return_value={'state':'ready'}))
        self.learner=IdleLearning(self.temp.name,self.engine,idle=lambda:9999)
        self.learner.explore=AsyncMock(return_value='Isolated fixture exploration')
        self.learner.last_activity=time.monotonic()-1000

    async def test_idle_resource_gates_and_persisted_settings(self):
        learner=self.learner
        self.assertEqual(await learner.ready(),'Disabled')
        learner.settings=dict(DEFAULTS,enabled=True)
        self.assertEqual(await learner.ready(),'')
        learner.busy=lambda:True;self.assertIn('foreground',await learner.ready());learner.busy=lambda:False
        learner.os_idle=lambda:0;self.assertEqual(await learner.ready(),'Waiting for idle');learner.os_idle=lambda:9999
        learner.transcodes=SimpleNamespace(list=lambda:[{'state':'running'}]);self.assertEqual(await learner.ready(),'Paused for transcoding')
        learner.transcodes=None;self.engine.url='';self.assertEqual(await learner.ready(),'Connect a model to practice')
        await learner.configure(dict(DEFAULTS,enabled=True,review_rounds=3))
        self.assertEqual(IdleLearning(self.temp.name,self.engine).settings['review_rounds'],3)

    async def test_activity_cancels_practice_without_promoting(self):
        learner=self.learner;learner.settings=dict(DEFAULTS,enabled=True)
        entered=asyncio.Event()
        async def generate(messages):entered.set();await asyncio.Event().wait()
        learner.generate=generate;learner.cycle_task=asyncio.create_task(learner.cycle())
        await asyncio.wait_for(entered.wait(),2);await learner.activity()
        self.assertTrue(learner.cycle_task.cancelled());self.assertFalse(learner.reports[-1]['promoted'])
        self.assertEqual(learner.reports[-1]['state'],'paused');self.assertEqual(learner.experience.counts(),{})

    async def test_paired_gate_saves_only_improving_lessons_and_undo_excludes_retrieval(self):
        learner=self.learner;learner.settings=dict(DEFAULTS,enabled=True,review_rounds=2,codebase_practice=True)
        from helpers.practical_practice import cases as practical_cases
        cases={name:practical_cases(seed,'codebase-evidence',count) for name,seed,count in [('train',1234,2),('validation',100003+1234,6)]};expected={t['prompt']:t['expected'] for split in cases.values() for t in split}
        calls=[]
        async def generate(messages):
            learner.calls+=1;calls.append(messages.copy())
            if 'Write a concise reusable' in messages[0]['content']:return 'Track stack state and apply string operations in order.'
            first=messages[1]['content'];learned='Track stack state' in messages[0]['content']
            train=first in {c['prompt'] for c in cases['train']}
            return json.dumps(expected[first]) if train or learned else 'null'
        learner.generate=generate
        with patch('beta.idle_learning.practical_cases',side_effect=[cases['train'],cases['validation']]):await learner.cycle()
        report=learner.reports[-1];self.assertEqual(report['state'],'completed');self.assertTrue(report['promoted'])
        self.assertEqual(report['gate']['summary']['wins'],6);self.assertEqual(learner.experience.counts(),{'verified':1})
        self.assertEqual(report['gate']['rule']['minimum_wins'],3)
        from helpers.experience_memory import format_context
        self.assertEqual(format_context('stack string operations',learner.experience),'')
        self.assertIn('Track stack state',format_context('codebase stack string operations',learner.experience))
        self.assertEqual(len(calls),15)
        await learner.undo();self.assertEqual(format_context('codebase stack string operations',learner.experience),'')
        self.assertTrue(learner.reports[-1]['revoked'])

    async def test_recursive_upgrade_beats_the_incumbent_and_preserves_known_successes(self):
        from helpers.experience_memory import format_context
        from helpers.practical_practice import cases

        learner = self.learner
        learner.settings = dict(DEFAULTS, enabled=True, codebase_practice=True)
        first_holdout = cases(11, 'codebase-evidence', 6)
        next_holdout = cases(21, 'codebase-evidence', 6)
        easier = {case['id'] for case in first_holdout[:3] + next_holdout[:3]}
        first_method = 'Use the exact definition when reviewing codebase files.'
        revision = 'Match the exact identifier and verify its definition in the original codebase file.'
        attempts = []

        async def answer(case, context='', training=False):
            attempts.append((case['id'], context, training))
            passed = training or revision in context or (first_method in context and case['id'] in easier)
            return json.dumps(case['expected']) if passed else 'null'

        learner.answer = answer
        learner.respond = AsyncMock(side_effect=[first_method, revision])
        splits = [cases(10, 'codebase-evidence', 2), first_holdout,
                  cases(20, 'codebase-evidence', 2), next_holdout]
        with patch('beta.idle_learning.practical_cases', side_effect=splits):
            await learner.cycle()
            first = learner.reports[-1]
            self.assertTrue(first['promoted'])
            await learner.cycle()
        upgraded = learner.reports[-1]
        self.assertTrue(upgraded['promoted'])
        self.assertEqual(upgraded['parent_experience'], first['experience_id'])
        self.assertEqual(upgraded['gate']['summary']['baseline'], 3)
        self.assertEqual(upgraded['gate']['summary']['learned'], 6)
        self.assertTrue(any(row['regression'] and row['passed'] for row in upgraded['carry_checks']))
        for _, context, training in attempts[15:]:
            if not training and revision in context:
                self.assertNotIn(first_method, context)
        lesson_prompt = json.loads(learner.respond.await_args.args[0][1]['content'])
        self.assertEqual(lesson_prompt['previous_verified_lesson'], first_method)
        self.assertTrue(lesson_prompt['previous_failures'])
        self.assertFalse({row['id'] for row in next_holdout} & {row['id'] for row in lesson_prompt['previous_failures']})
        self.assertIn(revision, format_context('codebase file definition', learner.experience))
        self.assertNotIn(first_method, format_context('codebase file definition', learner.experience))
        await learner.undo()
        self.assertIn(first_method, format_context('codebase file definition', learner.experience))

    def test_near_ceiling_skill_transfer_rotates_through_other_skills(self):
        learner = self.learner
        learner.settings = dict(DEFAULTS, enabled=True, skill_transfer=True)
        learner.reports = [dict(state='completed', focused_replay=True, improvement_target='skill-transfer',
                                gate={'summary': {'total': 6, 'baseline': 5}})]
        other_skills = []
        for _ in range(3):
            family = learner.next_replay_family()
            self.assertNotEqual(family, 'skill-transfer')
            other_skills.append(family)
            learner.reports.append(dict(state='completed', focused_replay=True, improvement_target=family))
        self.assertEqual(len(set(other_skills)), 3)
        self.assertEqual(learner.next_replay_family(), 'skill-transfer')

    async def test_watchable_one_off_session_keeps_idle_preference_and_yields_to_activity(self):
        learner=self.learner;learner.last_activity=time.monotonic();learner.os_idle=lambda:0
        entered=asyncio.Event()
        async def generate(messages):entered.set();await asyncio.Event().wait()
        learner.generate=generate
        result=await learner.begin();await asyncio.wait_for(entered.wait(),2)
        self.assertTrue(result['running']);self.assertFalse(learner.settings['enabled'])
        self.assertEqual(await learner.ready(),'')
        status=learner.status();self.assertEqual(status['live']['stage'],'training')
        self.assertIn('problem',status['live']);self.assertTrue(status['events'])
        learner.watch_until=0;self.assertEqual(await learner.ready(),'Waiting for idle')
        await learner.activity();self.assertFalse(learner.manual)
        self.assertFalse(learner.status()['running']);self.assertEqual(learner.status()['live']['stage'],'paused')

    async def test_completed_live_scores_and_history_are_persisted(self):
        learner=self.learner;learner.settings=dict(DEFAULTS,enabled=True,review_rounds=1)
        async def generate(messages):return 'A reusable lesson' if 'Write a concise reusable' in messages[0]['content'] else 'null'
        learner.generate=generate;await learner.cycle()
        status=learner.status();self.assertEqual(status['live']['completed'],15)
        self.assertEqual(status['live']['baseline_done'],6);self.assertEqual(status['live']['candidate_done'],6)
        self.assertEqual(len(status['reports'][0]['rows']),12)
        self.assertTrue(status['reports'][0]['rows'][0]['prompt'])
        restored=IdleLearning(self.temp.name,self.engine)
        self.assertEqual(restored.status()['live']['completed'],15)
        self.assertEqual(restored.status()['calls'],learner.reports[-1]['calls'])
        self.assertEqual(restored.status()['events'][-1]['label'],'Practice finished; candidate did not pass')
        self.assertFalse(restored.status()['running'])

    async def test_no_promotion_when_candidate_does_not_improve(self):
        learner=self.learner;learner.settings=dict(DEFAULTS,enabled=True,review_rounds=1)
        async def generate(messages):return 'Generic lesson' if 'Write a concise reusable' in messages[0]['content'] else 'null'
        learner.generate=generate;await learner.cycle()
        self.assertEqual(learner.reports[-1]['state'],'completed');self.assertFalse(learner.reports[-1]['promoted'])
        self.assertEqual(learner.experience.counts(),{})

    async def test_validation_resumes_after_last_scored_answer(self):
        learner=self.learner;learner.settings=dict(DEFAULTS,enabled=True,review_rounds=1,codebase_practice=True)
        from helpers.practical_practice import cases as practical_cases
        train=practical_cases(1,'codebase-evidence',2)
        validation=practical_cases(2,'codebase-evidence',6)
        first=validation[0]['id']
        second=validation[1]['id']
        seen=[]
        paused=False
        async def answer(case,context='',training=False):
            nonlocal paused
            if case['id']==second and not paused:
                paused=True
                raise asyncio.CancelledError()
            seen.append(case['id'])
            return 'null'
        learner.answer=answer
        learner.respond=AsyncMock(return_value='Check the observed state.')
        with patch('beta.idle_learning.practical_cases',side_effect=[train,validation]):
            with self.assertRaises(asyncio.CancelledError):
                await learner.cycle()
            await learner.cycle()
        self.assertEqual(seen.count(first),2)
        self.assertEqual(learner.reports[-1]['gate']['summary']['total'],6)
        self.assertEqual(learner.reports[-1]['state'],'completed')

    async def test_model_change_or_request_failure_prevents_promotion(self):
        learner=self.learner;learner.settings=dict(DEFAULTS,enabled=True)
        learner.generate=AsyncMock(side_effect=RuntimeError('fixture inference failed'))
        await learner.cycle();self.assertEqual(learner.reports[-1]['state'],'failed')
        self.assertFalse(learner.reports[-1]['promoted']);self.assertEqual(learner.experience.counts(),{})

    async def test_legacy_daily_cap_is_ignored_and_no_request_budget_remains(self):
        learner=self.learner;learner.settings=dict(DEFAULTS,enabled=True,daily_cycles=1)
        from datetime import datetime,timezone
        learner.reports=[{'day':datetime.now(timezone.utc).date().isoformat()}]
        self.assertEqual(await learner.ready(),'')

    async def test_stream_request_is_ephemeral_tool_free_and_bounded(self):
        from tests.test_beta_ui import FixtureEngine,UpstreamHandler
        engine=FixtureEngine();self.learner.engine=engine;self.learner.started=time.monotonic()
        try:
            self.learner.calls=1000;self.learner.started=time.monotonic()-36000
            text=await self.learner.generate([dict(role='user',content='Synthetic practice fixture')])
            self.assertIn('streaming UI test',text)
            payload=UpstreamHandler.last_request
            self.assertTrue(payload['v6_temporary']);self.assertEqual(payload['v6_mode'],'chat')
            self.assertNotIn('max_tokens',payload);self.assertEqual(self.learner.calls,1001)
            self.assertIsNone(self.learner.request_id)
        finally:await engine.close()

    async def test_tools_are_observed_before_a_final_answer_and_context_retries(self):
        from beta.idle_learning import ContextFilled
        learner=self.learner
        learner.generate=AsyncMock(side_effect=[ContextFilled(),json.dumps({'tool':'run_code','arguments':{'code':'[1,2,3].reduce((a,b)=>a+b,0)'}}),'6'])
        answer=await learner.respond([dict(role='system',content='Return JSON'),dict(role='user',content='Sum 1, 2, 3')])
        self.assertEqual(answer,'6');self.assertEqual(learner.generate.await_count,3)
        self.assertTrue(any(e.get('tool')=='run_code' and e.get('passed') for e in learner.events))
        last=learner.generate.call_args[0][0][-1]['content'];self.assertIn('Observed sandbox result',last);self.assertIn('6',last)

    async def test_arbitrary_host_tool_is_rejected(self):
        learner=self.learner;learner.generate=AsyncMock(side_effect=[json.dumps({'tool':'run_command','arguments':{'command':'whoami'}}),'false'])
        await learner.respond([dict(role='system',content='Return JSON'),dict(role='user',content='Practice')])
        self.assertTrue(any(e.get('tool')=='run_command' and e.get('passed') is False for e in learner.events))

    async def test_recovery_preserves_observed_results_and_accepts_tagged_code_calls(self):
        from beta.idle_learning import ContextFilled,IncompleteResponse
        learner=self.learner;learner.current='recovery-fixture'
        learner.generate=AsyncMock(side_effect=['<<TOOL:run_code>>{"code":"40+2"}<<END_TOOL>>',ContextFilled(),IncompleteResponse('empty stream'),'```json\n42\n```'])
        answer=await learner.respond([dict(role='system',content='Return JSON'),dict(role='user',content='Compute 40+2')],require_json=True)
        self.assertEqual(answer,'42')
        saved=json.loads((learner.root/'recovery-fixture.checkpoint.json').read_text())
        self.assertEqual(saved['observations'][0]['result']['result'],42)
        last=learner.generate.call_args[0][0][-1]['content'];self.assertIn('42',last);self.assertIn('Compute 40+2',last)

    async def test_bad_json_repairs_without_ending_the_session(self):
        self.learner.generate=AsyncMock(side_effect=['I can help with that.','[1,2,3]'])
        answer=await self.learner.respond([dict(role='system',content='Return JSON'),dict(role='user',content='Return an array')],require_json=True)
        self.assertEqual(answer,'[1,2,3]');self.assertTrue(any('non-JSON' in event['label'] for event in self.learner.events))

    async def test_interrupted_response_resumes_sandbox_observations_after_restart(self):
        learner=self.learner
        learner.current='interrupted-fixture'
        messages=[dict(role='system',content='Return JSON'),dict(role='user',content='Compute 40+2')]
        learner.generate=AsyncMock(side_effect=['<<TOOL:run_code>>{"code":"40+2"}<<END_TOOL>>',asyncio.CancelledError()])
        with self.assertRaises(asyncio.CancelledError):
            await learner.respond(messages,require_json=True)
        restored=IdleLearning(self.temp.name,self.engine)
        restored.current=learner.current
        restored.generate=AsyncMock(return_value='42')
        self.assertEqual(await restored.respond(messages,require_json=True),'42')
        self.assertIn('42',restored.generate.call_args.args[0][-1]['content'])
        self.assertEqual(await restored.respond(messages,require_json=True),'42')
        restored.generate.assert_awaited_once()

    async def test_http_context_error_is_recoverable_and_null_delta_is_ignored(self):
        import httpx
        from beta.idle_learning import ContextFilled
        real_client=httpx.AsyncClient
        transport=httpx.MockTransport(lambda request:httpx.Response(400,json={'error':'Context window exceeded'}))
        with patch('beta.idle_learning.httpx.AsyncClient',side_effect=lambda **kwargs:real_client(transport=transport,**kwargs)):
            with self.assertRaises(ContextFilled):await self.learner.generate([{'role':'user','content':'test'}])
        frames='data: '+json.dumps({'choices':[{'delta':{'content':None}}]})+'\n\n'
        frames+='data: '+json.dumps({'choices':[{'delta':{'content':'42'}}]})+'\n\ndata: [DONE]\n\n'
        transport=httpx.MockTransport(lambda request:httpx.Response(200,text=frames))
        with patch('beta.idle_learning.httpx.AsyncClient',side_effect=lambda **kwargs:real_client(transport=transport,**kwargs)):
            self.assertEqual(await self.learner.generate([{'role':'user','content':'test'}]),'42')


class IdleRoutes(unittest.TestCase):
    def test_repeat_and_stop_with_idle_learning_disabled(self):
        from fastapi.testclient import TestClient
        from beta.server import create_app
        class Engine:
            async def close(self):pass
        with tempfile.TemporaryDirectory() as directory,TestClient(create_app(directory,Engine())) as client:
            client.get('/')
            headers={'X-V6-Beta':'1'}
            repeat=client.put('/api/learning/repeat?enabled=true',headers=headers).json()
            self.assertTrue(repeat['repeat'])
            self.assertFalse(repeat['settings']['enabled'])
            stopped=client.post('/api/learning/stop',headers=headers).json()
            self.assertFalse(stopped['repeat'])
            self.assertEqual(stopped['phase'],'Practice stopped')

    def test_authorization_settings_validation_and_no_lesson_undo(self):
        from fastapi.testclient import TestClient
        from beta.server import create_app
        class Engine:
            async def close(self):pass
        with tempfile.TemporaryDirectory() as directory,TestClient(create_app(directory,Engine())) as client:
            self.assertEqual(client.get('/api/learning').status_code,401);client.get('/')
            self.assertFalse(client.get('/api/learning').json()['settings']['enabled'])
            self.assertEqual(client.post('/api/learning/settings',json=DEFAULTS).status_code,403)
            headers={'X-V6-Beta':'1'}
            self.assertEqual(client.post('/api/learning/settings',headers=headers,json=dict(DEFAULTS,review_rounds=99)).status_code,422)
            self.assertEqual(client.post('/api/learning/settings',headers=headers,json=dict(DEFAULTS,enabled=True)).status_code,200)
            self.assertEqual(client.post('/api/learning/undo',headers=headers).status_code,409)
            self.assertEqual(client.post('/api/learning/watch').status_code,403)
            self.assertEqual(client.post('/api/learning/watch',headers=headers).status_code,200)
            self.assertEqual(client.post('/api/learning/start',headers=headers).status_code,409)
            self.assertEqual(client.post('/api/learning/stop',headers=headers).status_code,200)
            self.assertFalse(client.post('/api/learning/pause',headers=headers).json()['settings']['enabled'])


if __name__=='__main__':unittest.main()
