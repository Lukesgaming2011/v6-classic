import asyncio
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from beta.server import create_app
from beta.player import Library,PlayerCommands


class Engine:
    async def close(self):pass
    async def status(self):return {'state':'offline'}


class PlayerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.engine=Engine();self.app=create_app(self.root/'data',self.engine)
        self.client=TestClient(self.app);self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.client.get('/');self.headers={'X-V6-Beta':'1'}
    def post(self,path,**kwargs):return self.client.post(path,headers=self.headers,**kwargs)
    def upload(self):return self.post('/api/player/upload',files={'file':('Sample song.wav',b'RIFFsample media bytes','audio/wav')}).json()['id']

    def test_file_upload_and_range_playback_stay_separate_from_chats(self):
        key=self.upload();items=self.client.get('/api/player/library').json()
        self.assertEqual(items[0]['title'],'Sample song');self.assertEqual(self.client.get('/api/chats').json(),[])
        response=self.client.get('/api/player/files/'+key,headers={'Range':'bytes=0-3'})
        self.assertEqual(response.status_code,206);self.assertEqual(response.content,b'RIFF')
        self.assertEqual(self.client.get('/api/player/files/not-a-key').status_code,404)

    def test_folder_import_references_originals_and_deduplicates(self):
        folder=self.root/'music';folder.mkdir();(folder/'One.mp3').write_bytes(b'fixture')
        sub=folder/'Album';sub.mkdir();(sub/'Two.mp4').write_bytes(b'fixture')
        result=self.post('/api/player/folders',json={'path':str(folder)}).json();self.assertEqual(result['added'],1)
        self.post('/api/player/folders',json={'path':str(folder),'recursive':True})
        self.assertEqual(len(self.client.get('/api/player/library').json()),2)
        self.assertEqual(list(self.app.state.library.files.iterdir()),[])
        (folder/'One.mp3').unlink()
        self.assertFalse(next(t for t in self.client.get('/api/player/library').json() if t['title']=='One')['available'])

    def test_invalid_inputs_and_session_guards(self):
        self.assertEqual(self.post('/api/player/upload',files={'file':('bad.html',b'<script>','text/html')}).status_code,400)
        self.assertEqual(self.post('/api/player/folders',json={'path':str(self.root/'missing')}).status_code,400)
        fresh=TestClient(self.app)
        self.assertEqual(fresh.get('/api/player/library').status_code,401)
        self.assertEqual(self.post('/api/player/command',json={'action':'volume','value':50}).status_code,400)
        self.assertEqual(self.post('/api/player/command',json={'action':'delete'}).status_code,422)

    def test_command_needs_live_ui_and_matching_track(self):
        result=self.post('/api/player/command',json={'action':'pause'}).json();self.assertFalse(result['verified'])
        self.assertEqual(self.post('/api/player/command',json={'action':'play','target':'missing'}).json()['status'],'error')

    def test_player_commands_use_acknowledged_ui_state(self):
        key=self.upload();self.post('/api/player/claim',json={'client':'fixture-client'})
        result=[]
        worker=threading.Thread(target=lambda:result.append(self.post('/api/player/command',json={'action':'play','target':'sample'}).json()))
        worker.start()
        try:
            for _ in range(100):
                events=self.client.get('/api/player/events?client=fixture-client').json()['commands']
                if events:break
                time.sleep(.01)
            self.assertEqual(events[0]['track_id'],key)
            wrong=self.post('/api/player/ack',json={'client':'other-client','id':events[0]['id'],'state':{'playing':True}}).json()
            self.assertFalse(wrong['accepted'])
            self.post('/api/player/ack',json={'client':'fixture-client','id':events[0]['id'],'state':{'playing':True,'track_id':key,'title':'Sample song'}})
        finally:worker.join(10)
        self.assertEqual(result[0]['status'],'success');self.assertTrue(result[0]['verified'])

    def test_tool_token_is_scoped_to_command_endpoint(self):
        client=TestClient(self.app);headers={'Authorization':'Bearer '+self.engine.player_token}
        self.assertEqual(client.post('/api/player/command',headers=headers,json={'action':'status'}).status_code,200)
        self.assertEqual(client.get('/api/chats',headers=headers).status_code,401)
        self.assertEqual(client.get('/api/player/library',headers=headers).status_code,401)
        self.assertNotIn(self.engine.player_token,self.client.get('/api/status').text)

    def test_phone_buttons_require_scoped_auth_and_valid_payloads(self):
        fresh=TestClient(self.app);headers={'Authorization':'Bearer '+self.engine.player_token}
        with patch('helpers.media_handoff.execute',return_value={'status':'success','verified':True}) as handoff,patch('helpers.phone_mirror.execute',return_value={'status':'success','verified':True}) as mirror:
            self.assertEqual(fresh.post('/api/media/play-on-pc',json={'expected_title':'Track'}).status_code,401)
            self.assertEqual(fresh.post('/api/media/phone-mirror',json={'action':'start'}).status_code,401)
            self.assertEqual(fresh.post('/api/media/play-on-pc',headers=headers,json={'expected_title':'Track','expected_artist':'Artist'}).status_code,200)
            handoff.assert_called_once_with({'expected_title':'Track','expected_artist':'Artist'})
            self.assertEqual(fresh.post('/api/media/phone-mirror',headers=headers,json={'action':'start'}).status_code,200)
            mirror.assert_called_once_with('start')
            self.assertEqual(self.post('/api/media/phone-mirror',json={'action':'shell'}).status_code,422)
            self.assertEqual(self.post('/api/media/play-on-pc',json={'expected_title':''}).status_code,422)

    def test_false_playback_ack_does_not_claim_success(self):
        async def run():
            commands=PlayerCommands();commands.claim('client')
            future=asyncio.create_task(commands.command({'action':'play'}));await asyncio.sleep(0)
            item=commands.events('client')['commands'][0]
            commands.acknowledge('client',item['id'],{'playing':False})
            return await future
        result=asyncio.run(run());self.assertFalse(result['verified']);self.assertEqual(result['status'],'error')

    def test_music_commands_keep_supersonic_route_inside_workspace(self):
        from helpers.fast_commands import try_execute
        calls=[]
        with patch.dict('os.environ',{'V6_PLAYER_URL':'http://127.0.0.1:18866'}):
            result=try_execute('play some music',[],lambda *args:calls.append(args) or 'Favorites playlist playback requested in Supersonic (100 songs, shuffled).',{'control_player':{},'play_music':{}})
        self.assertEqual(calls[0][0],'play_music');self.assertIn('Supersonic',result['reply'])
