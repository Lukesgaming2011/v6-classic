import asyncio
import hashlib
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image
from helpers.learning_sandbox import LearningSandbox
from helpers.nas_music import NasMusic
from helpers import phone_media
from tools import adjust_image
from beta.store import SessionStore
from beta.chat_learning import ChatLearning


class ToolRegistryTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_wasm_persistence_and_failed_revision(self):
        with tempfile.TemporaryDirectory() as temp:
            sandbox=LearningSandbox(Path(temp)/'sandbox')
            args=dict(name='double_number',code='function execute(args){return args.n*2}',tests=[dict(arguments=dict(n=n),expected=n*2) for n in (-3,0,7)])
            result=await sandbox.execute('create_tool',args)
            self.assertTrue(result.get('verified'),result)
            fresh=LearningSandbox(Path(temp)/'sandbox')
            self.assertEqual((await fresh.execute('call_tool',dict(name=args['name'],arguments=dict(n=11))))['result'],22)
            failed=await fresh.execute('create_tool',dict(args,code='function execute(args){return 0}'))
            self.assertFalse(failed['verified'])
            self.assertEqual(fresh.tools.get(args['name'])['revision'],1)
            blocked=await fresh.execute('write_file',dict(path='../learned-tools/forged.json',text='{}'))
            self.assertEqual(blocked['status'],'error')
            path=fresh.tools.root/'double_number.json';manifest=json.loads(path.read_text());manifest['code']='function execute(){return 999}';path.write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):fresh.tools.get(args['name'])

    async def test_reserved_names_duplicate_tests_and_type_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            sandbox=LearningSandbox(Path(temp)/'sandbox')
            tests=[dict(arguments=dict(n=n),expected=1) for n in range(3)]
            for name in ('run_code','../escape'):
                with self.assertRaises(ValueError):await sandbox.tools.create(dict(name=name,code='function execute(){return 1}',tests=tests))
            with self.assertRaises(ValueError):await sandbox.tools.create(dict(name='same_input',code='function execute(){return 1}',tests=[tests[0]]*3))
            result=await sandbox.tools.create(dict(name='typed_result',code='function execute(){return true}',tests=tests))
            self.assertFalse(result['verified'])


class ImageTests(unittest.TestCase):
    def test_pixels_alpha_source_and_non_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'image.png';im=Image.new('RGBA',(12,8),(180,100,60,128));im.putpixel((0,0),(220,220,220,0));im.save(path)
            original=path.read_bytes()
            first=json.loads(adjust_image.execute(dict(input_path=str(path),brightness=.5)))
            self.assertTrue(first['verified'],first)
            second=json.loads(adjust_image.execute(dict(input_path=str(path),brightness=.5)))
            self.assertNotEqual(first['path'],second['path']);self.assertEqual(path.read_bytes(),original)
            with Image.open(first['path']) as out:
                self.assertEqual(out.size,im.size);self.assertEqual(out.getchannel('A').tobytes(),im.getchannel('A').tobytes());self.assertLess(out.getpixel((1,1))[0],180)
            self.assertFalse(json.loads(adjust_image.execute(dict(input_path=str(path),output_path=str(path))))['verified'])

    def test_verified_attachment_and_rejected_hash(self):
        from beta.generated_artifacts import collect
        with tempfile.TemporaryDirectory() as temp:
            store=SessionStore(Path(temp)/'chat');self.addCleanup(store.close);chat=store.create()['id'];msg=store.add(chat,'assistant','Done')
            image=Path(temp)/'output.png';Image.new('RGB',(4,4),'gray').save(image)
            event=dict(kind='artifact',tool='adjust_image',verified=True,artifact=dict(kind='image',path=str(image),sha256='bad'))
            self.assertEqual(collect(store,chat,msg,[event]),[])
            event['artifact']['sha256']=hashlib.sha256(image.read_bytes()).hexdigest()
            result=collect(store,chat,msg,[event]);self.assertEqual(len(result),1);self.assertEqual(len(store.messages(chat)[0]['attachments']),1)


class ChatLearningTests(unittest.TestCase):
    def test_user_only_temporary_secret_deletion_and_setting(self):
        with tempfile.TemporaryDirectory() as temp:
            store=SessionStore(temp);self.addCleanup(store.close);chat=store.create()['id'];scratch=store.create(temporary=True)['id']
            store.add(chat,'user','I prefer quiet acoustic music at night.')
            store.add(chat,'assistant','Remember that this fake output file exists.')
            store.add(scratch,'user','I prefer temporary private music.')
            store.add(chat,'user','Remember my password is SECRET123')
            learner=ChatLearning(store)
            self.assertEqual(learner.status()['notes'],1)
            self.assertIn('quiet acoustic',learner.context('quiet acoustic music'))
            self.assertNotIn('fake output',learner.context('fake output'))
            learner.configure(False);self.assertEqual(ChatLearning(store).context('quiet acoustic music'),'')
            learner.configure(True);store.delete(chat);self.assertEqual(learner.status()['notes'],0)


class NasTests(unittest.TestCase):
    def test_found_offline_and_no_false_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)/'Artist';folder.mkdir();song=folder/'My Song.mp3';song.write_bytes(b'fixture')
            library=NasMusic(temp);library.scan()
            with patch('mutagen.File',return_value={'title':['My Song'],'artist':['Artist']}):
                self.assertEqual(library.lookup('My Song','Artist')['state'],'found')
                self.assertEqual(library.lookup('My Song','Other Artist')['state'],'not_found')
            library.scanning=True;self.assertEqual(library.lookup('Missing','Artist')['state'],'checking')
            library=NasMusic(Path(temp)/'offline');library.scan();self.assertEqual(library.lookup('A','B')['state'],'unavailable')


class PhoneTests(unittest.TestCase):
    def test_navidrome_position_and_state_are_used_without_control_access(self):
        from helpers import subsonic_api as api
        base=dict(title='Track',artist='Artist',username='Lukee',playerName='Symfonium',minutesAgo=2,duration=205,positionMs=42005,playbackRate=1.5)
        for state in ('playing','paused'):
            with patch.object(api,'_parse_config',return_value=('server','Lukee','id')),patch.object(api,'_api_get',return_value={'nowPlaying':{'entry':[dict(base,state=state)]}}):
                r=phone_media.reported_status('No phone')
                self.assertAlmostEqual(r['position'],42.005);self.assertEqual(r['playing'],state=='playing')
                self.assertTrue(r['position_observed']);self.assertEqual(r['playback_rate'],1.5)
                self.assertFalse(r['connected']);self.assertFalse(r['verified'])
        with patch.object(api,'_parse_config',return_value=('server','Lukee','id')),patch.object(api,'_api_get',return_value={'nowPlaying':{'entry':[dict(base,state='playing',positionMs=None)]}}):
            self.assertFalse(phone_media.reported_status('No phone')['position_observed'])

    def test_navidrome_fallback_is_same_account_metadata_without_controls(self):
        from helpers import subsonic_api
        row=dict(title='Track',artist='Artist',username='Lukee',playerName='Symfonium',minutesAgo=1,duration=240,coverArt='fallback-cover-fixture')
        with patch.object(subsonic_api,'_parse_config',return_value=('server','Lukee','id')),patch.object(subsonic_api,'_api_get',return_value={'nowPlaying':{'entry':[row]}}),patch.object(subsonic_api,'get_cover_art',return_value='data:image/png;base64,fixture') as cover:
            result=phone_media.reported_status('No phone')
            self.assertTrue(result['metadata_only']);self.assertFalse(result['connected']);self.assertFalse(result['playing']);self.assertFalse(result['verified'])
            self.assertEqual(result['artwork'],'data:image/png;base64,fixture');phone_media.reported_status('No phone');self.assertEqual(cover.call_count,1)
        for changed in (dict(row,username='Other'),dict(row,playerName='Other app'),dict(row,minutesAgo=30)):
            with patch.object(subsonic_api,'_parse_config',return_value=('server','Lukee','id')),patch.object(subsonic_api,'_api_get',return_value={'nowPlaying':{'entry':[changed]}}):
                self.assertEqual(phone_media.reported_status('No phone')['status'],'error')

    sample='''Session #0:
 package=other.player
 state=PlaybackState {state=3, position=10}
 metadata: description=Wrong song, Other
Session #1:
 package=app.symfonik.music.player
 state=PlaybackState {state=2, position=12000}
 metadata: description=Right song, Right artist, Album
'''
    def test_scope_status_to_symfonium(self):
        result=phone_media.parse_status(self.sample)
        self.assertFalse(result['playing']);self.assertEqual(result['title'],'Right song');self.assertEqual(result['position'],12)
        self.assertFalse(phone_media.parse_status('package=other.player')['active'])

    def test_samsung_named_playback_state(self):
        sample=self.sample.replace('state=2, position=12000','state=PLAYING(3), position=12000')
        result=phone_media.parse_status(sample)
        self.assertTrue(result['active']);self.assertTrue(result['playing']);self.assertEqual(result['title'],'Right song')

    def test_phone_timeline_advances_only_while_playing_and_reports_seek_capability(self):
        sample=self.sample.replace('state=2, position=12000','state=PLAYING(3), position=12000, speed=1.0, updated=100000, actions=256')
        result=phone_media.parse_status(sample,uptime=110)
        self.assertEqual(result['position'],22);self.assertTrue(result['seekable'])
        paused=phone_media.parse_status(sample.replace('PLAYING(3)','PAUSED(2)'),uptime=110)
        self.assertEqual(paused['position'],12)

    def test_handoff_pause_rejects_stale_song_and_checks_paused_song_identity(self):
        before=dict(active=True,playing=True,title='Track',artist='Artist')
        args=dict(action='pause',expected_title='Track',expected_artist='Artist')
        with patch.object(phone_media,'device',return_value='test'),patch.object(phone_media,'status',return_value=dict(before,title='Other')),patch.object(phone_media,'adb') as adb:
            self.assertFalse(phone_media.execute(args)['verified']);adb.assert_not_called()
        with patch.object(phone_media,'device',return_value='test'),patch.object(phone_media,'status',side_effect=[before]+[dict(before,title='Other',playing=False)]*6),patch.object(phone_media,'adb',return_value='Broadcast completed'),patch.object(phone_media.time,'sleep'):
            self.assertFalse(phone_media.execute(args)['verified'])
        with patch.object(phone_media,'device',return_value='test'),patch.object(phone_media,'status',side_effect=[before,dict(before,playing=False)]),patch.object(phone_media,'adb',return_value='Broadcast completed'),patch.object(phone_media.time,'sleep'):
            self.assertTrue(phone_media.execute(args)['verified'])

    def test_seek_verified_on_same_track_and_rejects_changed_track(self):
        before=dict(active=True,playing=False,title='Track',artist='Artist',position=12,seekable=True,duration=240)
        with patch.object(phone_media,'device',return_value='test'),patch.object(phone_media,'status',side_effect=[before,dict(before,position=90)]),patch.object(phone_media,'adb',return_value='Broadcast completed') as adb,patch.object(phone_media.time,'sleep'):
            result=phone_media.execute(dict(action='seek',position=90,expected_title='Track'))
            self.assertTrue(result['verified']);self.assertIn('COMMAND seek_relative',adb.call_args.args[0][-1]);self.assertIn('INT_PARAMETER 78',adb.call_args.args[0][-1])
        with patch.object(phone_media,'device',return_value='test'),patch.object(phone_media,'status',return_value=before),patch.object(phone_media,'adb') as adb:
            self.assertEqual(phone_media.execute(dict(action='seek',position=90,expected_title='Old Track'))['status'],'error');adb.assert_not_called()
            self.assertEqual(phone_media.execute(dict(action='seek',position=300))['status'],'error')

    def test_phone_cover_and_duration_require_same_song_artist_album(self):
        from helpers import subsonic_api as api,phone_media_details as details
        details._cache.clear()
        observed=dict(title='Fixture Grenade',artist='Bruno Mars',album='Album')
        row=dict(observed,username='Lukee',playerName='Symfonium',duration=222,coverArt='cover-id')
        with patch.object(api,'_parse_config',return_value=('server','Lukee','id')),patch.object(api,'_api_get',return_value={'nowPlaying':{'entry':[row]}}),patch.object(api,'get_cover_art',return_value='data:image/png;base64,fixture') as cover:
            result=details.lookup(observed);self.assertEqual(result['duration'],222);self.assertTrue(result['artwork']);details.lookup(observed);self.assertEqual(cover.call_count,1)
        self.assertFalse(details.matches(observed,dict(row,artist='Other Artist')))
        self.assertFalse(details.matches(observed,dict(row,album='Different album')))

    def test_command_and_observed_verification(self):
        before=dict(active=True,playing=False,title='Track',position=0)
        with patch.object(phone_media,'device',return_value='test'),patch.object(phone_media,'status',side_effect=[before,dict(before,playing=True)]),patch.object(phone_media,'adb',return_value='Broadcast completed') as adb,patch.object(phone_media.time,'sleep'):
            self.assertTrue(phone_media.execute({'action':'play'})['verified'])
            command=adb.call_args.args[0][-1];self.assertIn('--async',command);self.assertIn('--receiver-foreground',command)
        with patch.object(phone_media,'device',return_value='test'),patch.object(phone_media,'status',return_value=before),patch.object(phone_media,'adb',return_value='Broadcast completed'),patch.object(phone_media.time,'sleep'):
            self.assertFalse(phone_media.execute({'action':'play'})['verified'])
        with patch.object(phone_media,'adb',return_value='List of devices attached\na\tdevice\nb\tdevice'):
            with self.assertRaises(ValueError):phone_media.device()

    def test_broadcast_timeout_does_not_claim_phone_is_disconnected(self):
        with patch('tools.control_phone._run_adb',return_value=(1,'Error: ADB command timed out after 8s',b'')):
            with self.assertRaisesRegex(ValueError,'Playback may have changed'):phone_media.adb(['shell','am','broadcast'])


class SpotifyTests(unittest.TestCase):
    def test_spotify_browser_origin_requires_matching_document(self):
        from helpers.browser_media import spotify_match
        session=dict(title='Riptide (feat. Ilan Kidron)')
        doc=dict(ControlType='Document',Name=session['title']+' - Spotify',Value='https://open.spotify.com/collection/tracks')
        self.assertTrue(spotify_match(session,[doc]))
        self.assertTrue(spotify_match(session,[dict(doc,Name=session['title']+' • Sigala, Jaxomy, Ilan Kidron')]))
        self.assertFalse(spotify_match(session,[dict(doc,Value='https://example.com')]))
        self.assertFalse(spotify_match(session,[dict(doc,Name='Unrelated tab')]))
        self.assertFalse(spotify_match(session,[dict(doc,Value='https://open.spotify.com.evil.example/track/123')]))

    def test_real_mp3_verification_tags_and_catalog_preservation(self):
        import shutil
        import sqlite3
        import subprocess
        from helpers.ripper_video import settings
        from helpers.ripper_audio import download
        from helpers.ripper_audio import database
        from mutagen.id3 import ID3
        _,ffmpeg=settings(Path(__file__).resolve().parents[2].parent/'Music ripper')
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'cli_ripper.py').touch();(root/'config.json').write_text(json.dumps({'ffmpeg_path':str(ffmpeg)}))
            sample=root/'sample.mp3'
            subprocess.run([str(ffmpeg),'-v','error','-f','lavfi','-i','sine=frequency=440:duration=1','-y',str(sample)],check=True,capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            with database(root/'nexus_v2.db') as db:
                db.execute('CREATE TABLE local_vault(video_id TEXT PRIMARY KEY,friendly_name TEXT,local_path TEXT,format_type TEXT,art_path TEXT,is_video INTEGER)')
                db.execute('INSERT INTO local_vault VALUES(?,?,?,?,?,?)',('abcdefghijk','existing video',str(root/'video.mp4'),'mp4','',1))
            destination=root/'downloads';output=destination/'fixture.mp3'
            class FakeYdl:
                def __init__(self,options):pass
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def extract_info(self,*args,**kwargs):shutil.copy2(sample,output);return dict(id='abcdefghijk',filepath=str(output))
            result=download(root,'abcdefghijk',dict(track_title='Fixture song',artist='Fixture artist',album='Fixture album',duration=1),lambda e:None,destination,FakeYdl)
            self.assertEqual(ID3(result['path'])['TIT2'].text,['Fixture song'])
            self.assertEqual(ID3(result['path'])['TPE1'].text,['Fixture artist'])
            with database(root/'nexus_v2.db') as db:
                self.assertEqual(db.execute('SELECT is_video FROM local_vault').fetchone()[0],1)
                self.assertEqual(db.execute('SELECT is_video FROM v6_audio_downloads').fetchone()[0],0)
            with self.assertRaisesRegex(ValueError,'verification failed'):
                download(root,'abcdefghijk',dict(duration=200),lambda e:None,destination,FakeYdl)

    def test_metadata_match_rejects_cover_and_wrong_duration(self):
        from helpers.spotify_match import choose
        session=dict(title='Perfect',artist='Ed Sheeran',duration=263)
        entry=dict(id='abcdefghijk',title='Ed Sheeran - Perfect (Official Audio)',channel='Ed Sheeran',duration=263)
        self.assertEqual(choose(session,[entry])['kind'],'audio')
        self.assertIsNone(choose(session,[dict(entry,title='Ed Sheeran - Perfect cover')]))
        self.assertIsNone(choose(session,[dict(entry,duration=500)]))
        self.assertIsNone(choose(session,[entry,dict(entry,id='bcdefghijkl')]))


if __name__=='__main__':unittest.main()
