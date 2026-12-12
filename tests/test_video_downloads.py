import asyncio
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from beta.server import create_app
from beta.video_downloads import VideoDownloads
from helpers.media_video_source import youtube_id,recognize
from helpers.ripper_video import download,register
from helpers.download_folder import default_download_folder

VIDEO='abcdefghijk'


class VideoTests(unittest.TestCase):
    def test_clear_history_keeps_file_and_active_job_and_persists(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);manager=VideoDownloads(root)
            output=root/'original.mp4';output.write_bytes(b'video')
            jobs=[dict(id='completed',state='completed',path=str(output),title='Finished',video_id=VIDEO),
                  dict(id='active',state='downloading',title='Active',video_id='12345678901')]
            for job in jobs:
                manager.jobs[job['id']]=job
                manager.save(job)
            manager.clear_activity()
            self.assertEqual([x['title'] for x in manager.recent_activity('download')],['Active'])
            self.assertTrue(output.is_file())
            restored=VideoDownloads(root)
            self.assertNotIn('Finished',restored.context_text('download'))
            self.assertEqual(manager.get('completed')['state'],'completed')

    def test_download_folder_defaults_persists_and_resets(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);manager=VideoDownloads(root)
            self.assertEqual(manager.get_settings()['folder'],str(default_download_folder()))
            chosen=root/'Custom downloads'
            self.assertEqual(manager.set_settings(str(chosen))['folder'],str(chosen))
            self.assertFalse(chosen.exists()) # Created at download time, not when editing preferences.
            self.assertEqual(VideoDownloads(root).get_settings()['folder'],str(chosen))
            self.assertTrue(manager.set_settings('')['is_default'])
            with self.assertRaises(ValueError):manager.set_settings('relative/path')
            file=root/'file.txt';file.touch()
            with self.assertRaises(ValueError):manager.set_settings(str(file/'child'))

    def test_new_destination_receives_file_without_moving_old_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root=self.temp_root=Path(directory);self.prepare(root)
            first=download(root,VIDEO,lambda event:None,self.fake_ydl,self.probe,output_dir=root/'one')
            second=download(root,VIDEO,lambda event:None,self.fake_ydl,self.probe,output_dir=root/'two')
            self.assertEqual(Path(second['path']).parent,root/'two');self.assertFalse(second['existing'])
            self.assertTrue(Path(first['path']).is_file())

    def test_jobs_deduplicate_and_restart_as_interrupted(self):
        with tempfile.TemporaryDirectory() as directory:
            manager=VideoDownloads(directory,ripper_root=Path(directory)/'ripper')
            video={'video_id':VIDEO,'title':'Fixture'}
            with patch('beta.video_downloads.threading.Thread'):
                first=manager.start(video);second=manager.start(video)
                self.assertEqual(first['id'],second['id'])
                with self.assertRaisesRegex(ValueError,'already downloading'):
                    manager.start({'video_id':'12345678901','title':'Another fixture'})
            restored=VideoDownloads(directory,ripper_root=Path(directory)/'ripper')
            self.assertEqual(restored.get(first['id'])['state'],'interrupted')
            manager.close();restored.close()

    def test_stop_active_worker_cleans_only_its_staged_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.prepare(root)
            destination = root / 'downloads'
            destination.mkdir()
            existing = destination / 'existing.mp4'
            existing.write_bytes(b'keep')
            (root / 'yt_dlp.py').write_text(
                "from pathlib import Path\nimport time\n"
                "class YoutubeDL:\n"
                "    def __init__(self, options): self.options = options\n"
                "    def __enter__(self): return self\n"
                "    def __exit__(self, *args): pass\n"
                "    def extract_info(self, url, download):\n"
                "        Path(self.options['outtmpl']).with_name('fixture.mp4.part').write_bytes(b'partial')\n"
                "        for _ in range(200):\n"
                "            self.options['progress_hooks'][0]({'status': 'downloading'})\n"
                "            time.sleep(0.05)\n"
                "        raise RuntimeError('fixture timed out')\n",
                encoding='utf-8',
            )
            manager = VideoDownloads(root / 'state', ripper_root=root)
            manager.set_settings(str(destination))
            with patch.dict(os.environ, {'PYTHONPATH': str(root)}):
                key = manager.start({'video_id': VIDEO, 'title': 'Fixture'})['id']
                deadline = time.monotonic() + 8
                while not list(destination.glob('.v6-download-*/fixture.mp4.part')) and time.monotonic() < deadline:
                    time.sleep(.05)
            self.assertTrue(list(destination.glob('.v6-download-*/fixture.mp4.part')))
            self.assertEqual(manager.cancel(key)['state'], 'stopping')
            while manager.get(key)['state'] in ('stopping', 'downloading') and time.monotonic() < deadline:
                time.sleep(.05)
            self.assertEqual(manager.get(key)['state'], 'cancelled')
            self.assertEqual(list(destination.iterdir()), [existing])
            self.assertEqual(existing.read_bytes(), b'keep')
            manager.close()

    def test_cancel_route_accepts_beta_session_or_player_token(self):
        class Engine:
            async def close(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            engine = Engine()
            app = create_app(directory, engine)
            manager = app.state.video_downloads
            with patch('beta.video_downloads.threading.Thread'):
                key = manager.start({'video_id': VIDEO, 'title': 'Fixture'})['id']
            route = f'/api/now-playing/download/{key}/cancel'
            with TestClient(app) as client:
                self.assertEqual(client.post(route).status_code, 401)
                client.get('/')
                self.assertEqual(client.post(route).status_code, 403)
                auth = {'Authorization': 'Bearer ' + engine.player_token}
                self.assertEqual(client.post(route, headers=auth).json()['state'], 'stopping')
                self.assertEqual(client.post(route, headers={'X-V6-Beta': '1'}).json()['state'], 'stopping')

    def test_url_validation_rejects_other_hosts_and_playlists(self):
        self.assertEqual(youtube_id('https://www.youtube.com/watch?v='+VIDEO+'&list=other'),VIDEO)
        self.assertEqual(youtube_id('youtu.be/'+VIDEO),VIDEO)
        for url in ('https://youtube.com.evil/watch?v='+VIDEO,'https://youtube.com/playlist?list=test','https://user@youtube.com/watch?v='+VIDEO,'file:///test'):
            self.assertIsNone(youtube_id(url))

    def test_recognition_requires_matching_visible_document_and_unique_url(self):
        session={'title':'Current video'}
        doc={'ControlType':'Document','Name':'Current video - YouTube','Value':'youtube.com/watch?v='+VIDEO}
        self.assertEqual(recognize(session,[doc])['video_id'],VIDEO)
        self.assertIsNone(recognize({'title':'Other video'},[doc]))
        self.assertIsNone(recognize(session,[dict(doc,IsOffscreen=True)]))
        self.assertIsNone(recognize(session,[doc,dict(doc,Value='youtube.com/watch?v=12345678901')]))

    def test_address_bar_fallback_still_requires_matching_document(self):
        session={'title':'Current video'}
        doc={'ControlType':'Document','Name':'(19) Current video - YouTube'}
        address={'ControlType':'Edit','Name':'Address and search bar','Value':'https://youtu.be/'+VIDEO}
        self.assertEqual(recognize(session,[doc,address])['video_id'],VIDEO)
        self.assertIsNone(recognize(session,[address]))

    def test_exact_youtube_window_can_corroborate_visible_address_bar(self):
        session={'title':'Current video'}
        window={'ControlType':'Window','Name':'Current video - YouTube - Google Chrome'}
        address={'ControlType':'Edit','AutomationId':'addressEditBox','Value':'https://youtu.be/'+VIDEO}
        self.assertEqual(recognize(session,[window,address])['video_id'],VIDEO)
        self.assertIsNone(recognize(session,[window,{**address,'IsOffscreen':True}]))
        self.assertIsNone(recognize({'title':'Other video'},[window,address]))

    def prepare(self,root):
        (root/'cli_ripper.py').touch();(root/'ffmpeg.exe').touch();(root/'ffprobe.exe').touch()
        (root/'config.json').write_text(json.dumps({'ffmpeg_path':str(root/'ffmpeg.exe')}))

    def fake_ydl(self,options):
        self.options=options;root=self.temp_root
        class YDL:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def extract_info(self,url,download):
                path=Path(options['outtmpl']).parent/(VIDEO+'.mp4');path.write_bytes(b'fixture-video')
                return {'id':VIDEO,'title':'Fixture video','filepath':str(path)}
        return YDL()

    def probe(self,*args,**kwargs):return NS(returncode=0,stdout='{"streams":[{"codec_type":"video"}]}')

    def test_verified_download_registers_exact_file_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as directory:
            root=self.temp_root=Path(directory);self.prepare(root)
            result=download(root,VIDEO,lambda event:None,self.fake_ydl,self.probe,output_dir=root/'vault')
            self.assertTrue(Path(result['path']).is_file());self.assertTrue(self.options['noplaylist'])
            conn=sqlite3.connect(root/'nexus_v2.db')
            try:self.assertEqual(conn.execute('SELECT local_path,is_video FROM local_vault').fetchone(),(result['path'],1))
            finally:conn.close()
            again=download(root,VIDEO,lambda event:None,lambda opts:self.fail('Must not download twice'),self.probe,output_dir=root/'vault')
            self.assertTrue(again['existing'])

    def test_failed_video_verification_does_not_register_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root=self.temp_root=Path(directory);self.prepare(root)
            with self.assertRaisesRegex(ValueError,'verified as video'):
                download(root,VIDEO,lambda event:None,self.fake_ydl,lambda *a,**k:NS(returncode=0,stdout='{"streams":[]}'),output_dir=root/'vault')
            self.assertFalse((root/'nexus_v2.db').exists())

    def test_audio_record_is_preserved_when_video_is_registered(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);register(root,VIDEO,'Video',root/'video.mp4')
            conn=sqlite3.connect(root/'nexus_v2.db')
            try:
                conn.execute('UPDATE local_vault SET local_path=?,is_video=0 WHERE video_id=?',('original.mp3',VIDEO));conn.commit()
                register(root,VIDEO,'New video',root/'new.mp4')
                self.assertEqual(conn.execute('SELECT local_path FROM local_vault').fetchone()[0],'original.mp3')
                self.assertEqual(conn.execute('SELECT local_path FROM v6_video_downloads').fetchone()[0],str(root/'new.mp4'))
            finally:conn.close()

    def test_download_rejects_fabricated_final_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);self.prepare(root)
            class YDL:
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def extract_info(self,*args,**kwargs):return {'id':VIDEO,'filepath':str(root/'elsewhere.mp4')}
            with self.assertRaisesRegex(ValueError,'expected MP4'):
                download(root,VIDEO,lambda event:None,lambda opts:YDL(),self.probe,output_dir=root/'vault')

    def test_routes_require_auth_and_fresh_session_on_download(self):
        class Engine:
            async def close(self):pass
        with tempfile.TemporaryDirectory() as directory:
            app=create_app(directory,Engine());downloads=app.state.video_downloads
            session={'id':'current','title':'Video','source':'Chrome'}
            app.state.media_request=lambda *args:{'sessions':[session]}
            with TestClient(app) as client:
                self.assertEqual(client.post('/api/now-playing/download',json={'session_id':'current'}).status_code,401)
                client.get('/')
                with patch.object(downloads,'candidate',return_value={'available':True,'video':{'video_id':VIDEO,'title':'Video'}}),patch.object(downloads,'start',return_value={'state':'queued','id':'job'}) as start:
                    self.assertEqual(client.post('/api/now-playing/download',json={'session_id':'current'}).status_code,403)
                    result=client.post('/api/now-playing/download',headers={'X-V6-Beta':'1'},json={'session_id':'current'})
                    self.assertEqual(result.json()['state'],'queued');self.assertEqual(start.call_count,1)
                    result=client.post('/api/now-playing/download',headers={'X-V6-Beta':'1'},
                                       json={'session_id':'current','expected_video_id':'12345678901'})
                    self.assertEqual(result.status_code,409);self.assertEqual(start.call_count,1)
                    app.state.media_request=lambda *args:{'sessions':[]}
                    result=client.post('/api/now-playing/download',headers={'X-V6-Beta':'1'},json={'session_id':'current'})
                    self.assertEqual(result.status_code,409);self.assertEqual(start.call_count,1)


if __name__=='__main__':unittest.main()
