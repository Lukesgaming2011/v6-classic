import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from helpers.transcode_jobs import Queue, plan, executable, preset_name
from helpers.transcode_convert import conversion
from helpers.fast_commands import parse_command
from scripts.transcode_worker import run, verify


class TranscodeTests(unittest.TestCase):
    def test_movie_main_feature_and_tv_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);src=root/'movies';src.mkdir();movie=src/'Example';movie.mkdir()
            (movie/'extra.mkv').write_bytes(b'x');(movie/'main.mkv').write_bytes(b'xxx')
            args=dict(src_dir=str(src),dst_root=str(root/'out'),preset='basic blue ray')
            payload=plan(args);self.assertEqual(payload['preset'],'Blue-ray basic')
            self.assertEqual(len(payload['items']),1);self.assertTrue(payload['items'][0]['input'].endswith('main.mkv'))
            self.assertFalse((root/'out').exists())
            self.assertEqual(len(plan(dict(args,include_extras=True))['items']),2)
            tv=plan(dict(src_dir=str(movie),dst_root=str(root/'out'),show_name='Show',season=2),'tv')
            self.assertTrue(tv['items'][0]['output'].endswith('Season 02/S02E01.mp4'.replace('/',__import__('os').sep)))

    def test_exact_request_preserves_paths_and_rejects_compound(self):
        query='can you transcode the movies here "C:\\Users\\ExampleUser\\Blue-ray" to here "E:\\Movies" use the basic blue ray movie'
        name,args=parse_command(query);self.assertEqual(name,'transcode_movie');self.assertIn('ExampleUser',args['src_dir'])
        self.assertEqual(preset_name(args['preset']),'Blue-ray basic')
        self.assertIsNone(parse_command(query+' and delete the originals'))

    def test_deduplicate_and_serialize_and_cancel(self):
        with tempfile.TemporaryDirectory() as directory,patch('helpers.transcode_jobs.executable',return_value='fixture'):
            q=Queue(directory);p=dict(engine='ffmpeg',format='mp4',items=[dict(input='source',output='output')])
            first=q.start(p,launch=False);self.assertEqual(q.start(p,launch=False)['id'],first['id'])
            with self.assertRaises(ValueError):q.start(dict(p,format='mkv'),launch=False)
            second=q.start(dict(p,items=[dict(input='other',output='second')]),launch=False)
            self.assertFalse(q.claim(second['id']));self.assertTrue(q.claim(first['id']));self.assertFalse(q.claim(second['id']))
            self.assertEqual(q.list()[0]['id'],first['id'])
            q.cancel(first['id']);self.assertTrue(q.cancelled(first['id']))
            q.save(first['id'],state='cancelled');self.assertTrue(q.claim(second['id']))
            self.assertEqual(Queue(directory).get(first['id'])['state'],'cancelled')

    def test_stale_worker_is_interrupted(self):
        with tempfile.TemporaryDirectory() as directory,patch('helpers.transcode_jobs.executable',return_value='fixture'):
            q=Queue(directory);job=q.start(dict(engine='ffmpeg',items=[dict(input='a',output='b')]),launch=False)
            q.save(job['id'],state='running',pid=99999999,process_created=0)
            with q.db() as db:db.execute('UPDATE jobs SET heartbeat=0')
            self.assertEqual(q.list()[0]['state'],'interrupted')

    def test_conversion_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            src=Path(directory)/'movie.mp4';src.touch()
            with self.assertRaises(ValueError):conversion(dict(input_path=str(src),output_format='mp4'))
            with self.assertRaises(ValueError):conversion(dict(input_path=str(src),output_format='exe'))
            with self.assertRaises(ValueError):conversion(dict(input_path=str(src),output_format='mkv',output_path='../x.mkv'))

    def test_status_and_cancel_routes_require_session_and_csrf(self):
        from fastapi.testclient import TestClient
        from beta.server import create_app
        class Engine:
            async def close(self):pass
        with tempfile.TemporaryDirectory() as directory,patch('helpers.transcode_jobs.executable',return_value='fixture'):
            app=create_app(directory,Engine());job=app.state.transcodes.start(dict(engine='ffmpeg',items=[dict(input='a',output='b')]),launch=False)
            with TestClient(app) as client:
                self.assertEqual(client.get('/api/transcodes').status_code,401)
                client.get('/');data=client.get('/api/transcodes').json()['jobs'][0]
                self.assertNotIn('payload',data)
                self.assertEqual(client.post('/api/transcodes/'+job['id']+'/cancel').status_code,403)
                self.assertEqual(client.post('/api/transcodes/'+job['id']+'/cancel',headers={'X-V6-Beta':'1'}).status_code,200)
                self.assertTrue(app.state.transcodes.cancelled(job['id']))


class RealEncodeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.src=self.root/'fixture.mkv'
        subprocess.run([executable('ffmpeg'),'-hide_banner','-loglevel','error','-f','lavfi','-i','testsrc2=size=320x180:rate=24',
                        '-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','3','-c:v','libx264','-c:a','aac',str(self.src)],check=True,capture_output=True)
        self.q=Queue(self.root/'jobs')

    def tearDown(self):self.temp.cleanup()

    def wait(self,key,timeout=60):
        deadline=time.monotonic()+timeout;states=[]
        while time.monotonic()<deadline:
            job=self.q.get(key);states.append(job['state'])
            if job['state'] not in ('queued','running','verifying'):
                import os,psutil
                if job.get('pid') and job['pid']!=os.getpid():
                    try:psutil.Process(job['pid']).wait(timeout=10)
                    except psutil.NoSuchProcess:pass
                return job,states
            time.sleep(.1)
        self.fail('Worker did not finish in time')

    def test_detached_ffmpeg_and_existing_output_verification(self):
        dst=self.root/'result.mp4';payload=conversion(dict(input_path=str(self.src),output_path=str(dst)))
        job=self.q.start(payload);finished,states=self.wait(job['id'])
        self.assertEqual(finished['state'],'completed',finished.get('error'));verify(dst,3)
        self.assertEqual(finished['completed'],1);self.assertEqual(finished['percent'],100)
        original=dst.read_bytes();repeat=self.q.start(payload);result,_=self.wait(repeat['id'])
        self.assertEqual(result['state'],'completed');self.assertEqual(dst.read_bytes(),original)
        dst.write_bytes(b'invalid existing file');repeat=self.q.start(payload);result,_=self.wait(repeat['id'])
        self.assertEqual(result['state'],'failed');self.assertEqual(dst.read_bytes(),b'invalid existing file')
        self.assertFalse(list(self.root.glob('*.partial*')))

    def test_handbrake_real_encode(self):
        dst=self.root/'handbrake.mp4'
        job=self.q.start(dict(engine='handbrake',preset='Fast 1080p30',items=[dict(input=str(self.src),output=str(dst))]))
        finished,states=self.wait(job['id'])
        self.assertEqual(finished['state'],'completed',finished.get('error'));verify(dst,3)
        self.assertIn('running',states)

    def test_audio_conversion_and_multi_file_batch(self):
        payload=conversion(dict(input_path=str(self.src),output_format='mp3',output_path=str(self.root/'audio.mp3')))
        payload['items'].append(dict(input=str(self.src),output=str(self.root/'second.mp3')))
        job=self.q.start(payload);finished,_=self.wait(job['id'])
        self.assertEqual(finished['state'],'completed',finished.get('error'));self.assertEqual(finished['completed'],2)
        verify(self.root/'audio.mp3',3,False);verify(self.root/'second.mp3',3,False)

    def test_worker_survives_starter_exit(self):
        import sys
        payload=conversion(dict(input_path=str(self.src),output_path=str(self.root/'after-parent-exit.mp4')))
        script='import json,sys; from helpers.transcode_jobs import Queue; print(Queue(sys.argv[1]).start(json.loads(sys.argv[2]))["id"],flush=True)'
        starter=subprocess.run([sys.executable,'-c',script,str(self.q.root),json.dumps(payload)],capture_output=True,text=True,timeout=15)
        self.assertEqual(starter.returncode,0,starter.stderr)
        finished,_=self.wait(starter.stdout.strip());self.assertEqual(finished['state'],'completed',finished.get('error'))
        verify(self.root/'after-parent-exit.mp4',3)

    def test_cancel_waiting_job_produces_no_file(self):
        payload=conversion(dict(input_path=str(self.src),output_path=str(self.root/'cancelled.mp4')))
        job=self.q.start(payload,launch=False);self.q.cancel(job['id']);run(self.q,job['id'])
        self.assertEqual(self.q.get(job['id'])['state'],'cancelled');self.assertFalse((self.root/'cancelled.mp4').exists())

    def test_failed_encoder_never_claims_completion(self):
        dst=self.root/'missing-preset.mp4'
        job=self.q.start(dict(engine='handbrake',preset='No Such Preset V6 Fixture',items=[dict(input=str(self.src),output=str(dst))]))
        finished,_=self.wait(job['id']);self.assertEqual(finished['state'],'failed');self.assertFalse(dst.exists())

    def test_cancel_running_encoder_removes_partial(self):
        from helpers import task_runtime
        long=self.root/'long.mkv'
        subprocess.run([executable('ffmpeg'),'-loglevel','error','-stream_loop','99','-i',str(self.src),'-c','copy',str(long)],check=True,capture_output=True)
        dst=self.root/'cancel-running.mp4'
        task = task_runtime.Task('encode-test')
        token = task_runtime.CURRENT.set(task)
        try:
            job = self.q.start(conversion(dict(input_path=str(long), output_path=str(dst))))
        finally:
            task_runtime.CURRENT.reset(token)
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            current=self.q.get(job['id'])
            if current['phase']=='Transcoding':break
            time.sleep(.05)
        else:self.fail('Encoder did not start')
        task.finish()
        self.assertEqual(task.cancel()['state'], 'stopping')
        finished,_=self.wait(job['id'])
        self.assertEqual(finished['state'],'cancelled',finished.get('error'))
        deadline=time.monotonic()+3
        while task.snapshot()['state'] != 'stopped' and time.monotonic()<deadline:time.sleep(.05)
        self.assertEqual(task.snapshot()['state'], 'stopped')
        self.assertFalse(dst.exists());self.assertFalse(list(self.root.glob('*.partial*')))


if __name__=='__main__':unittest.main()
