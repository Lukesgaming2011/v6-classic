import asyncio
from datetime import datetime,timedelta,timezone
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
import tempfile
from unittest.mock import AsyncMock,patch
from fastapi.testclient import TestClient
from beta.server import create_app
from helpers.now_playing import snapshot,control,artwork_uri,session_artwork,_ARTWORK_CACHE


class Session:
    def __init__(self,app,title,playing=True):
        self.source_app_user_model_id=app;self.title=title;self.playing=playing;self.calls=[];self.position=12
    async def try_get_media_properties_async(self):return NS(title=self.title,artist='Artist',album_title='Album')
    def get_playback_info(self):return NS(playback_status=4 if self.playing else 5,controls=NS(**{name:True for name in ('is_play_enabled','is_pause_enabled','is_next_enabled','is_previous_enabled','is_playback_position_enabled')}))
    def get_timeline_properties(self):return NS(start_time=timedelta(0),end_time=timedelta(seconds=120),position=timedelta(seconds=self.position),last_updated_time=datetime.now(timezone.utc))
    async def try_pause_async(self):self.calls.append('pause');self.playing=False;return True
    async def try_play_async(self):self.calls.append('play');self.playing=True;return True
    async def try_skip_next_async(self):self.calls.append('next');self.title='Next track';return True
    async def try_change_playback_position_async(self,value):self.calls.append(('seek',value));self.position=value/10_000_000;return True


class Manager:
    def __init__(self,sessions,current):self.sessions=sessions;self.current=current
    def get_sessions(self):return self.sessions
    def get_current_session(self):return self.current


class NowPlayingTests(unittest.TestCase):
    def test_lyrics_use_the_exact_supersonic_recording_and_ignore_untimed_text(self):
        from helpers.now_playing_lyrics import lookup

        payload={'lyricsList':{'structuredLyrics':[
            {'synced':False,'line':[{'value':'Untimed text'}]},
            {'synced':True,'offset':125,'line':[{'start':1000,'value':'Second line'},
                                               {'start':0,'value':'First line'}]},
        ]}}
        with patch('helpers.supersonic_app.current_track',return_value={
                'ID':'exact-id','Name':'Song','Artists':['Artist']} ) as native, patch(
                'helpers.subsonic_api._api_get',return_value=payload) as api:
            lines=lookup({'title':'Song','artist':'Artist','source':'Supersonic'})
        native.assert_called_once_with(start_if_needed=False)
        api.assert_called_once_with('','getLyricsBySongId',{'id':'exact-id'})
        self.assertEqual(lines,[{'start':125,'text':'First line'},{'start':1125,'text':'Second line'}])

    def test_supersonic_lyrics_fall_back_to_the_native_cache(self):
        from helpers.now_playing_lyrics import lookup

        track=dict(ID='exact-id', Name='Song', Artists=['Artist'], Album='Album', Duration=120_000_000_000)
        session=dict(title='Song', artist='Artist', duration=120, source='Supersonic')
        with tempfile.TemporaryDirectory() as folder, patch.dict('os.environ', LOCALAPPDATA=folder), patch(
                'helpers.supersonic_app.current_track', return_value=track), patch(
                'helpers.subsonic_api._api_get', return_value={'lyricsList': {'structuredLyrics': []}}):
            cache = Path(folder) / 'supersonic' / 'lrclib'
            cache.mkdir(parents=True)
            key = hashlib.md5(b'Song;Artist;Album;120', usedforsecurity=False).hexdigest()
            entry = cache / (key + '.txt')
            rows = [{'Start': 4.25, 'Text': 'Second'}, {'Start': 1, 'Text': 'First'}]
            entry.write_text(json.dumps(dict(synced=True, lines=rows)), encoding='utf-8')
            self.assertEqual(lookup(session), [{'start': 1000, 'text': 'First'}, {'start': 4250, 'text': 'Second'}])
            self.assertEqual(lookup(dict(session, duration=180)), [])
            entry.write_text(json.dumps(dict(synced=False, lines=rows)), encoding='utf-8')
            self.assertEqual(lookup(session), [])

    def test_modes_target_selected_session_and_require_observed_change(self):
        session=Session('fixture.exe','Song')
        base_info=session.get_playback_info
        modes=NS(shuffle=False,repeat=0)
        def info():
            value=base_info()
            value.controls.is_shuffle_enabled=value.controls.is_repeat_enabled=True
            value.is_shuffle_active=modes.shuffle;value.auto_repeat_mode=modes.repeat
            return value
        session.get_playback_info=info
        async def shuffle(value):modes.shuffle=value;return True
        session.try_change_shuffle_active_async=AsyncMock(side_effect=shuffle)
        session.try_change_auto_repeat_mode_async=AsyncMock(return_value=True)
        manager=Manager([session],session)
        fake_media=NS(MediaPlaybackAutoRepeatMode=int)
        with patch.dict('sys.modules',{'winrt.windows.media':fake_media}),patch('helpers.now_playing.asyncio.sleep',new_callable=AsyncMock):
            result=asyncio.run(control('shuffle',{'shuffle':True},manager))
            self.assertTrue(result['verified'])
            self.assertTrue(result['state']['shuffle'])
            result=asyncio.run(control('repeat',{'repeat':'all'},manager))
            self.assertFalse(result['verified'])
            self.assertEqual(result['state']['repeat'],'off')
        session.try_change_shuffle_active_async.assert_awaited_once_with(True)
        session.try_change_auto_repeat_mode_async.assert_awaited_once_with(2)

    def test_windows_reported_video_type_is_preserved(self):
        session=Session('chrome.exe','Fixture video')
        async def props():return NS(title='Fixture video',artist='Fixture channel',album_title='',playback_type=2)
        session.try_get_media_properties_async=props
        self.assertEqual(asyncio.run(snapshot(Manager([session],session)))['sessions'][0]['kind'],'video')

    def test_artwork_accepts_only_bounded_raster_data(self):
        self.assertTrue(artwork_uri(b'\x89PNG\r\n\x1a\nimage').startswith('data:image/png;base64,'))
        self.assertIsNone(artwork_uri(b'<svg onload="bad"/>'))
        self.assertIsNone(artwork_uri(b'\xff\xd8\xff'+b'x'*(2*1024*1024)))

    def test_artwork_is_cached_and_changes_with_track(self):
        _ARTWORK_CACHE.clear();props=NS(thumbnail=object())
        with patch('helpers.now_playing.read_artwork',new_callable=AsyncMock,return_value='data:image/png;base64,aQ==') as reader:
            first=asyncio.run(session_artwork(props,('app','song1')))
            self.assertEqual(asyncio.run(session_artwork(props,('app','song1'))),first)
            asyncio.run(session_artwork(props,('app','song2')))
            self.assertEqual(reader.await_count,2)
        _ARTWORK_CACHE.clear()

    def test_broken_artwork_does_not_hide_media_session(self):
        _ARTWORK_CACHE.clear();session=Session('chrome.exe','Video')
        async def props():return NS(title='Video',artist='',album_title='',thumbnail=object())
        session.try_get_media_properties_async=props
        with patch('helpers.now_playing.read_artwork',new_callable=AsyncMock,side_effect=OSError('Unavailable')):
            data=asyncio.run(snapshot(Manager([session],session)))
        self.assertEqual(data['sessions'][0]['title'],'Video')
        self.assertIsNone(data['sessions'][0]['artwork']);_ARTWORK_CACHE.clear()

    def test_quick_track_switch_drops_stale_art_and_retries_before_normal_expiry(self):
        session=Session('supersonic-fixture.exe','A')
        manager=Manager([session],session)
        album,cover,clock='Album A','A image',100
        async def props():return NS(title=session.title,artist='Artist',album_title=album,thumbnail=cover)
        async def read(reference):return reference
        session.try_get_media_properties_async=props
        def art():return asyncio.run(snapshot(manager))['sessions'][0]['artwork']
        with patch('helpers.now_playing.time',NS(monotonic=lambda:clock)),patch('helpers.now_playing.read_artwork',side_effect=read):
            self.assertEqual(art(),'A image')
            session.title,album,clock='B','Album B',101
            self.assertIsNone(art())
            session.title,album,clock='C','Album C',101.3
            self.assertIsNone(art())
            cover,clock='C image',103
            self.assertEqual(art(),'C image')
            clock=105
            self.assertEqual(art(),'C image')
            session.title,album,clock='D','Album D',106
            self.assertIsNone(art())
            clock=129
            self.assertIsNone(art(), 'An old cover stays hidden even when Windows is slow')
            cover,clock='D image',131.5
            self.assertEqual(art(),'D image')
            cover,clock=None,145
            self.assertEqual(art(),'D image', 'A missing sample must not clear the cover for this same track')

    def test_actual_playing_session_wins_over_paused_current(self):
        music=Session('supersonic.exe','Current song');browser=Session('chrome.exe','YouTube video',False)
        data=asyncio.run(snapshot(Manager([browser,music],browser)))
        self.assertEqual(data['sessions'][0]['title'],'Current song');self.assertEqual(data['sessions'][0]['kind'],'music')

    def test_browser_sessions_are_included_and_current_playing_wins(self):
        music=Session('supersonic.exe','Song');browser=Session('chrome.exe','YouTube video')
        data=asyncio.run(snapshot(Manager([music,browser],browser)))
        self.assertEqual(data['sessions'][0]['source'],'Chrome');self.assertEqual(len(data['sessions']),2)

    def test_control_targets_selected_session_without_global_keys(self):
        music=Session('supersonic.exe','Song');browser=Session('chrome.exe','Video');manager=Manager([music,browser],browser)
        data=asyncio.run(snapshot(manager));key=next(s['id'] for s in data['sessions'] if s['source']=='Supersonic')
        result=asyncio.run(control('pause',{'session_id':key},manager))
        self.assertTrue(result['verified']);self.assertEqual(music.calls,['pause']);self.assertEqual(browser.calls,[])

    def test_changed_track_rejects_stale_control(self):
        music=Session('supersonic.exe','Song');manager=Manager([music],music)
        key=asyncio.run(snapshot(manager))['current'];music.title='Different track'
        result=asyncio.run(control('pause',{'session_id':key},manager))
        self.assertFalse(result['verified']);self.assertEqual(music.calls,[])

    def test_skip_waits_for_delayed_track_metadata_without_repeating_command(self):
        music=Session('supersonic.exe','Song');manager=Manager([music],music);reads=0
        async def skip():music.calls.append('next');return True
        async def props():
            nonlocal reads
            reads+=1
            return NS(title='Next track' if reads>=5 else 'Song',artist='Artist',album_title='Album')
        music.try_skip_next_async=skip;music.try_get_media_properties_async=props
        with patch('helpers.now_playing.asyncio.sleep',new_callable=AsyncMock):result=asyncio.run(control('next',{},manager))
        self.assertTrue(result['verified']);self.assertEqual(music.calls,['next'])

    def test_single_song_skip_is_not_claimed_success_or_repeated(self):
        music=Session('supersonic.exe','Song');manager=Manager([music],music)
        async def skip():music.calls.append('next');return True
        music.try_skip_next_async=skip
        with patch('helpers.now_playing.asyncio.sleep',new_callable=AsyncMock):result=asyncio.run(control('next',{},manager))
        self.assertFalse(result['verified']);self.assertIn('only one song',result['error']);self.assertEqual(music.calls,['next'])

    def test_seek_uses_windows_ticks_and_verifies_position(self):
        music=Session('supersonic.exe','Song');manager=Manager([music],music)
        result=asyncio.run(control('seek',{'position':45},manager))
        self.assertTrue(result['verified']);self.assertEqual(music.calls,[('seek',450_000_000)])

    def test_no_session_does_not_invent_now_playing(self):
        data=asyncio.run(snapshot(Manager([],None)));self.assertFalse(data['active']);self.assertEqual(data['sessions'],[])

    def test_api_status_and_targeted_control_keep_session_guards(self):
        class Engine:
            async def close(self):pass
        with tempfile.TemporaryDirectory() as directory:
            engine=Engine();app=create_app(directory,engine);calls=[]
            def reader(action,value=None):
                calls.append((action,value))
                return {'active':True,'sessions':[{'id':'native-id','title':'A live song'}]} if action=='now_playing' else {'status':'success','verified':True}
            app.state.media_request=reader
            with TestClient(app) as client:
                self.assertEqual(client.get('/api/now-playing').status_code,401)
                client.get('/');self.assertEqual(client.get('/api/now-playing').json()['sessions'][0]['title'],'A live song')
                result=client.post('/api/now-playing/control',headers={'X-V6-Beta':'1'},json={'action':'pause','session_id':'native-id'})
                self.assertTrue(result.json()['verified']);self.assertEqual(calls[-1][1]['session_id'],'native-id')
                self.assertEqual(client.post('/api/now-playing/control',headers={'X-V6-Beta':'1'},json={'action':'volume'}).status_code,422)
