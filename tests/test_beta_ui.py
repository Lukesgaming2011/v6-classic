import base64
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import io
import json
import os
import re
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from PIL import Image
from beta.server import create_app
from beta.store import Store
from beta import media


class UpstreamHandler(BaseHTTPRequestHandler):
    last_request=None
    reply_chunks=None
    def log_message(self,*args): pass
    def do_POST(self):
        if self.headers.get('Authorization')!='Bearer fixture-secret': self.send_error(401);return
        if self.path!='/v1/chat/completions':self.send_error(404);return
        UpstreamHandler.last_request=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        chunks=self.reply_chunks or ['This is a **streaming UI test**. ', 'It uses a local fixture, not a V6 model.\n\n',
                '```python\nprint("hello, V6")\n```']
        frames=['data: '+json.dumps({'choices':[{'delta':{'content':c}}]})+'\n\n' for c in chunks]
        frames.append('data: [DONE]\n\n');body=''.join(frames).encode()
        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(body)));self.end_headers()
        for frame in frames:
            self.wfile.write(frame.encode());self.wfile.flush();time.sleep(.06)


class FixtureEngine:
    def __init__(self):
        self.server=ThreadingHTTPServer(('127.0.0.1',0),UpstreamHandler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.url=f'http://127.0.0.1:{self.server.server_port}';self.headers={'Authorization':'Bearer fixture-secret'}
    async def start(self): return await self.status()
    async def status(self): return dict(state='ready',label='UI test fixture')
    async def ensure_ready(self): pass
    async def close(self): self.server.shutdown();self.server.server_close()


class BetaTests(unittest.TestCase):
    def test_dj_mode_uses_local_lights_without_loading_model(self):
        endpoint = f'/api/chats/{self.chat()}/send'
        with patch.object(self.engine, 'ensure_ready', side_effect=AssertionError('Unexpected model call')), \
                patch('tools.control_lights.execute', side_effect=['DJ mode started for 30 seconds.', 'DJ mode stopped.']) as lights:
            start = self.post(endpoint, json={'text': 'DJ mode for 30 seconds'})
            stop = self.post(endpoint, json={'text': 'Stop DJ mode'})
        self.assertIn('DJ mode started for 30 seconds.', start.text)
        self.assertIn('DJ mode stopped.', stop.text)
        self.assertEqual([call.args[0] for call in lights.call_args_list], [
            {'action': 'dj_start', 'target': 'all', 'sync': 'beat', 'duration_seconds': 30},
            {'action': 'dj_stop'},
        ])

    def test_numbered_game_rename_and_simple_math_skip_model(self):
        folder=Path(self.temp.name)/'DS games'
        folder.mkdir()
        for name in ('002 0201 Mario Kart DS (EU).nds', '0389 - Animal Crossing.nds',
                     '004 Existing.nds', 'Existing.nds', '001 Notes.txt'):
            (folder/name).write_text(name,encoding='utf-8')
        endpoint=f'/api/chats/{self.chat()}/send'
        prompt=f'in this folder can u rename all the game by removing the weird numbers at the begining "{folder}"'
        with patch.object(self.engine,'ensure_ready',side_effect=AssertionError('Unexpected model call')):
            renamed=self.post(endpoint,json={'text':prompt})
            math=self.post(endpoint,json={'text':'whats 2=2'})
        self.assertIn('Renamed and verified 2 game file(s).',renamed.text)
        self.assertIn('would collide',renamed.text)
        self.assertIn('Yes, 2 = 2.',math.text)
        self.assertEqual({p.name:p.read_text(encoding='utf-8') for p in folder.iterdir()}, {
            'Mario Kart DS (EU).nds':'002 0201 Mario Kart DS (EU).nds',
            'Animal Crossing.nds':'0389 - Animal Crossing.nds',
            '004 Existing.nds':'004 Existing.nds', 'Existing.nds':'Existing.nds', '001 Notes.txt':'001 Notes.txt',
        })

    def test_target_fallback_rejects_invented_and_already_chosen_options(self):
        import httpx
        cases=(
            ('Office heater and garage heater are on. Turn it off.',
             ['office heater','garage heater'],True),
            ('Two locations are available. Book East Studio.',
             ['East Studio','West Studio'],False),
            ('East Studio and West Studio are available. Book East Studio.',
             ['East Studio','West Studio'],False),
        )
        for prompt,targets,clarifies in cases:
            with self.subTest(prompt=prompt):
                answer=json.dumps({'decision':'ask','targets':targets})
                response=httpx.Response(200,request=httpx.Request('POST','http://localhost'),
                                        json={'choices':[{'message':{'content':answer}}]})
                key=self.chat()
                with patch('beta.server.httpx.AsyncClient.post',return_value=response) as checker:
                    result=self.post(f'/api/chats/{key}/send',json={'text':prompt})
                self.assertEqual(result.status_code,200)
                self.assertIn('/v1/chat/completions',checker.call_args.args[0])
                chat=self.client.get(f'/api/chats/{key}').json()
                self.assertEqual(chat['messages'][-1]['text'].startswith('Which target should I use'),clarifies)

    def test_explicit_aggregation_uses_verified_tool_on_first_try(self):
        key=self.chat()
        endpoint=f'/api/chats/{key}/send'
        prompt='Records: [{"id":"a","amount":7},{"id":"a","amount":7},{"id":"b","amount":-2}]. Compute the sum of amount over unique ids. Return a JSON number.'
        response=self.post(endpoint,json={'text':prompt})
        self.assertEqual(response.status_code,200,response.text)
        chat=self.client.get(f'/api/chats/{key}').json()
        self.assertEqual(chat['messages'][-1]['text'],'5')
        events=chat['tasks'][-1]['events']
        self.assertEqual([(e['kind'],e['action']) for e in events],
                         [('tool_started','aggregate'),('tool_finished','aggregate')])
        self.assertTrue(events[-1]['verified'])

    def test_nas_movie_inventory_reports_actual_files_and_download(self):
        root=Path(self.temp.name)/'NAS movies'
        root.mkdir()
        movie=root/'Movie.mkv';movie.write_bytes(b'fixture')
        (root/'note.txt').write_text('not a movie',encoding='utf-8')
        response=self.client.put('/api/nas/connection',headers=self.headers,json={'movie_folders':str(root)})
        self.assertEqual(response.status_code,200)
        response=self.post(f'/api/chats/{self.chat()}/send',json={'text':'List every movie file on my NAS'})
        link=re.search(r'/api/nas/movie-reports/[a-f0-9]{32}',response.text)
        self.assertIsNotNone(link)
        report=self.client.get(link[0])
        self.assertEqual(report.status_code,200)
        self.assertEqual(report.text.splitlines(),[str(movie)])

    def test_reply_modes_send_no_application_token_cap(self):
        for thinking in ('instant','balanced','extended'):
            response=self.post(f'/api/chats/{self.chat()}/send',json={'text':'Hello','thinking':thinking})
            self.assertEqual(response.status_code,200)
            self.assertNotIn('max_tokens',UpstreamHandler.last_request)

    def test_font_and_style_persist_and_render(self):
        result=self.post('/api/appearance',json={'font':'sf-pro','weight':'thin'})
        self.assertEqual(result.status_code,200)
        self.assertIn('data-font="sf-pro" data-weight="thin"',self.client.get('/').text)

    def test_nas_settings_require_ui_and_do_not_redirect_a_saved_key(self):
        endpoint='/api/nas/connection'
        values={'sonarr':'http://nas.example:8989','media_mount':'/mnt/test'}
        self.assertEqual(self.client.put(endpoint,json=values).status_code,403)
        with patch('beta.nas_context.NasContext._key',return_value=''):
            saved=self.client.put(endpoint,json=values,headers={'x-v6-beta':'1'})
        self.assertEqual(saved.status_code,200)
        self.assertEqual(self.client.get(endpoint).json()['sonarr'],values['sonarr'])
        with patch('beta.nas_context.NasContext._key',return_value='fixture-key'):
            blocked=self.client.put(endpoint,json={**values,'sonarr':'http://different.example:8989'},headers={'x-v6-beta':'1'})
        self.assertEqual(blocked.status_code,400)
        self.assertEqual(self.client.get(endpoint).json()['sonarr'],values['sonarr'])

    def test_nas_alert_preference_defaults_on_and_persists_off(self):
        from beta.appearance import Appearance

        self.assertTrue(self.client.get('/api/appearance').json()['nas_alerts'])
        self.assertIn('id="nasAlertsSwitch"', self.client.get('/').text)
        saved = self.post('/api/appearance', json={'nas_alerts': False})
        self.assertEqual(saved.status_code, 200)
        self.assertIs(saved.json()['nas_alerts'], False)
        self.assertIs(Appearance(self.temp.name).get()['nas_alerts'], False)
        self.assertIn('data-nas-alerts="false"', self.client.get('/').text)
        self.assertIs(self.post('/api/appearance', json={'nas_alerts': True}).json()['nas_alerts'], True)

    def download_fixture(self):
        path=Path(self.temp.name)/'download-fixture.mp4';path.write_bytes(b'fixture-only')
        job={'id':'fixture-download','video_id':'abcdefghijk','title':'Context-aware fixture video',
             'state':'completed','path':str(path),'created':time.time(),'percent':100}
        manager=self.app.state.video_downloads;manager.jobs[job['id']]=job;manager.save(job)
        return path,job

    def test_download_context_reaches_model_without_inventing_video_content(self):
        path,job=self.download_fixture();key=self.chat()
        self.post(f'/api/chats/{key}/send',json={'text':'Where is the video I just downloaded?'})
        contexts=[m['content'] for m in UpstreamHandler.last_request['messages'] if 'V6 local download activity' in str(m.get('content'))]
        self.assertEqual(len(contexts),1);self.assertIn(job['title'],contexts[0]);self.assertIn('file_present',contexts[0])
        self.assertIn('Only metadata is provided',contexts[0])
        self.assertNotIn('V6 local download activity',self.client.get('/api/chats/'+key).text)
        path.unlink()
        self.post(f'/api/chats/{key}/send',json={'text':'Is that downloaded video still there?'})
        contents=' '.join(str(m['content']) for m in UpstreamHandler.last_request['messages'])
        self.assertIn('file_missing',contents);self.assertEqual(contents.count('V6 local download activity'),1)

    def test_temporary_chat_and_disabled_awareness_do_not_receive_downloads(self):
        self.download_fixture()
        temporary=self.post('/api/chats',json={'temporary':True}).json()['id']
        self.post(f'/api/chats/{temporary}/send',json={'text':'What video did I download?'})
        self.assertNotIn('Context-aware fixture video',json.dumps(UpstreamHandler.last_request))
        self.assertEqual(self.post('/api/media/download-awareness',json={'enabled':False}).status_code,200)
        key=self.chat();self.post(f'/api/chats/{key}/send',json={'text':'What video did I download?'})
        self.assertNotIn('Context-aware fixture video',json.dumps(UpstreamHandler.last_request))
        self.post('/api/media/download-settings',json={'folder':str(Path(self.temp.name)/'new-folder')})
        self.assertFalse(self.client.get('/api/media/download-settings').json()['context_enabled'])

    def test_download_status_requires_readable_nonempty_output(self):
        path,job=self.download_fixture()
        endpoint=f'/api/chats/{self.chat()}/send'
        for state,content,expected,observed in (
            ('completed',b'data','Download complete','completed'),
            ('completed',None,'expected file is missing','file_missing'),
            ('completed',b'','expected file is empty','file_empty'),
            ('processing',b'data','still processing','processing'),
        ):
            with self.subTest(state=state,content=content):
                if content is None:path.unlink(missing_ok=True)
                else:path.write_bytes(content)
                job['state']=state
                response=self.post(endpoint,json={'text':'Did the download finish?'})
                self.assertEqual(response.status_code,200)
                self.assertIn(expected,response.text)
                self.assertEqual(self.client.get('/api/now-playing/download/'+job['id']).json()['state'],observed)

    def test_themes_are_authenticated_persisted_and_rendered_before_first_paint(self):
        for theme in ('light','dark','black'):
            self.assertEqual(self.client.post('/api/appearance',json={'theme':theme}).status_code,403)
            self.assertEqual(self.post('/api/appearance',json={'theme':theme}).json()['theme'],theme)
            self.assertIn('data-theme="'+theme+'"',self.client.get('/').text)
        self.assertEqual(self.post('/api/appearance',json={'theme':'unrecognized'}).status_code,422)
        from beta.appearance import Appearance
        self.assertEqual(Appearance(self.temp.name).get()['theme'],'black')

    def test_custom_theme_colors_persist_when_switching_presets(self):
        palette={'custom_background':'#FFEEBB','custom_accent':'#220066'}
        self.assertEqual(self.post('/api/appearance',json={'theme':'custom',**palette}).status_code,200)
        self.assertEqual(self.post('/api/appearance',json={'custom_accent':'url(http://example.com)'}).status_code,422)
        self.assertEqual(self.post('/api/appearance',json={'theme':'dark'}).status_code,200)
        restored=self.post('/api/appearance',json={'theme':'custom'}).json()
        self.assertEqual(restored['custom_background'],'#ffeebb')
        self.assertEqual(restored['custom_accent'],'#220066')
        html=self.client.get('/').text
        self.assertIn('data-custom-background="#ffeebb"',html)
        self.assertIn('data-custom-accent="#220066"',html)

    def test_custom_background_defaults_to_gradient_and_accepts_a_local_image(self):
        self.assertEqual(self.client.get('/api/appearance').json()['custom_background_mode'],'gradient')
        route='/api/appearance/background'
        self.assertEqual(self.client.get(route).status_code,404)
        self.assertEqual(self.post(route,files={'file':('bad.png',b'bad','image/png')}).status_code,400)
        image=io.BytesIO()
        Image.new('RGB',(80,40),'red').save(image,'PNG')
        self.assertEqual(self.post(route,files={'file':('photo.png',image.getvalue(),'image/png')}).json()['url'],route)
        self.assertEqual(self.post('/api/appearance',json={'theme':'custom','custom_background_mode':'image'}).status_code,200)
        html=self.client.get('/').text
        self.assertIn('data-custom-background-mode="image"',html)
        self.assertIn('data-custom-background-image="true"',html)
        response=self.client.get(route)
        with Image.open(io.BytesIO(response.content)) as saved:self.assertEqual((saved.format,saved.size),('WEBP',(80,40)))

    def test_slang_greeting_gets_a_direct_reply(self):
        with patch.object(self.engine,'ensure_ready',side_effect=AssertionError('Greeting started a model')):
            response=self.post(f'/api/chats/{self.chat()}/send',json={'text':'wspp dawg'})
        self.assertIn('Hey! What’s up?',response.text)

    def test_mini_desktop_followup_and_listing_use_verified_local_actions(self):
        desktop=Path(self.temp.name)/'Desktop'
        desktop.mkdir()
        model=desktop/'Gemma 4 Mini.gguf'
        model.touch()
        script=desktop/'mini.py'
        def write(model_path,projector,folder,*,reuse):
            self.assertEqual(folder,desktop)
            self.assertEqual(reuse,model_path==model)
            script.write_text('# test fixture')
            return script,model_path.with_name('mmproj-test.gguf')
        key=self.chat()
        prompts=('code me a mini version of yourself on my desktop',f'use "{model}"','can you list all files in my desktop')
        with patch('helpers.coding_workflow.desktop_directory',return_value=desktop),patch('helpers.local_terminal_builder.write_terminal',side_effect=write) as build:
            for prompt in prompts:
                response=self.post(f'/api/chats/{key}/send',json={'text':prompt})
                self.assertEqual(response.status_code,200)
                if prompt==prompts[0]:
                    self.assertIn('Building the Mini terminal',response.text)
                    self.assertIn('event: code_preview',response.text)
        self.assertEqual(build.call_count,2)
        self.assertEqual(build.call_args.args[0],model)
        chat=self.client.get(f'/api/chats/{key}').json()
        self.assertIn('Saved',chat['messages'][1]['text'])
        self.assertEqual(chat['tasks'][0]['events'][-1]['kind'],'verified_file')
        self.assertEqual(chat['tasks'][0]['events'][-1]['path'],str(script))
        self.assertIn('mini.py',chat['messages'][-1]['text'])
        self.assertTrue(chat['tasks'][-1]['events'][-1]['verified'])

    def test_failed_desktop_build_has_no_success_or_model_fallback(self):
        key=self.chat()
        with patch('helpers.local_terminal_builder.write_terminal',return_value=(Path(self.temp.name)/'missing.py',None)), \
             patch.object(self.engine,'ensure_ready',side_effect=AssertionError('Build reached chat model')):
            response=self.post(f'/api/chats/{key}/send',json={'text':'code me a mini version of yourself on my desktop'})
        self.assertIn('event: error',response.text)
        self.assertNotIn('event: code_preview',response.text)
        self.assertNotIn('event: done',response.text)

    def test_bubble_style_persists_alongside_theme(self):
        self.assertEqual(self.post('/api/appearance',json={'bubble':'heart-frog'}).json()['bubble'],'heart-frog')
        self.assertEqual(self.post('/api/appearance',json={'theme':'black'}).json()['bubble'],'heart-frog')
        self.assertIn('data-bubble="heart-frog"',self.client.get('/').text)
        self.assertEqual(self.post('/api/appearance',json={'bubble':'unknown'}).status_code,422)

    def test_agent_tools_settings_and_tested_registry(self):
        from helpers.agent_settings import AgentSettings
        from helpers.tool_executor import execute_tool
        settings=AgentSettings(self.temp.name)
        endpoint='/api/agent-tools'
        self.assertIn('control_desktop',{tool['name'] for tool in self.client.get(endpoint).json()['native']})
        native=endpoint+'/native/control_desktop'
        self.assertEqual(self.client.post(native,json={'enabled':False}).status_code,403)
        self.assertEqual(self.post(native,json={'enabled':False}).status_code,200)
        calls=[]
        tools={'control_desktop':{'execute':lambda args:calls.append(args) or 'ok'}}
        result=execute_tool('open_app',{},tools,tool_allowed=lambda name:name not in settings.disabled())
        self.assertIn('disabled in Agent tools',result)
        self.assertEqual(calls,[])
        candidate=dict(name='double_value',description='Doubles the input',code='function execute(args){ return args.x * 2; }',
                       tests=[dict(arguments={'x':x},expected=x*2) for x in (-4,0,6)])
        self.post(endpoint+'/native/sandbox_tools',json={'enabled':False})
        self.assertEqual(self.post(endpoint+'/reusable',json=candidate).status_code,403)
        self.post(endpoint+'/native/sandbox_tools',json={'enabled':True})
        self.assertTrue(self.post(endpoint+'/reusable',json=candidate).json()['verified'])
        candidate['code']='function execute(args){return 99;}'
        self.assertFalse(self.post(endpoint+'/reusable',json=candidate).json()['verified'])
        self.assertEqual(self.client.get(endpoint).json()['reusable'][0]['revision'],1)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.engine=FixtureEngine();self.app=create_app(self.temp.name,self.engine)
        self.app.state.media_request=lambda *args:{'active':False,'sessions':[],'current':None}
        self.client=TestClient(self.app);self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.client.get('/');self.headers={'X-V6-Beta':'1'}
    def post(self,url,**kwargs):return self.client.post(url,headers=self.headers,**kwargs)
    def chat(self):return self.post('/api/chats').json()['id']

    def test_generated_image_output_folder_and_windows_viewer(self):
        folder=Path(self.temp.name)/'My images'
        response=self.client.put('/api/image-output',headers=self.headers,json={'folder':str(folder)})
        self.assertEqual(response.json()['folder'],str(folder))
        key=self.chat()

        async def render(request):
            Image.new('RGB',(32,32)).save(request['output'])

        with patch('beta.server.ImageWorker.render',side_effect=render),patch.object(self.engine,'close'):
            created=self.post(f'/api/chats/{key}/create-image',json={'prompt':'A city at night'})
        self.assertEqual(created.status_code,200,created.text)
        item=created.json()
        copies=list(folder.glob('*.png'))
        self.assertEqual(len(copies),1)
        self.assertEqual(copies[0].read_bytes(),self.client.get(item['url']).content)
        if os.name=='nt':
            with patch('beta.server.os.startfile') as launch:
                response=self.post(f'/api/generated-images/{item["id"]}/open')
            self.assertEqual(response.status_code,200)
            self.assertEqual(Path(launch.call_args.args[0]).read_bytes(),copies[0].read_bytes())
        store=self.app.state.store
        original=Path(store.attachment(item['id'],private=True)['path'])
        upload=store.uploads/'uploaded.png'
        Image.new('RGB',(32,32)).save(upload)
        store.attach(key,'uploaded.png','image','image/png',upload,upload.stat().st_size,'An upload')
        self.client.put('/api/image-output',headers=self.headers,json={'folder':''})
        response=self.client.delete(f'/api/chats/{key}',headers=self.headers)
        self.assertEqual(response.status_code,200,response.text)
        self.assertFalse(original.exists())
        self.assertFalse(original.with_suffix('.png.parts.json').exists())
        self.assertFalse(copies[0].exists())
        self.assertTrue(upload.exists())
        self.assertEqual(self.client.get('/api/generated-images').json(),[])

    def test_area_edit_validates_selection_and_forwards_it_with_owned_reference(self):
        key=self.chat()
        image=io.BytesIO()
        Image.new('RGB',(40,30),'red').save(image,'PNG')
        item=self.post(f'/api/chats/{key}/attachments',files={'file':('red.png',image.getvalue(),'image/png')}).json()
        endpoint=f'/api/chats/{key}/create-image'
        for region in ([0,0,0,1],[-.1,0,.5,.5],[.9,0,.5,.5]):
            result=self.post(endpoint,json={'prompt':'Make it blue','reference':item['id'],'region':region})
            self.assertEqual(result.status_code,422,result.text)
        result=self.post(endpoint,json={'prompt':'Make it blue','region':[0,0,.5,.5]})
        self.assertEqual(result.status_code,422,result.text)
        region=[.1,.2,.5,.5]
        async def render(request):
            self.assertEqual(request['region'],tuple(region))
            self.assertEqual(Path(request['reference']).read_bytes(),image.getvalue())
            Image.new('RGB',(40,30),'blue').save(request['output'])
        with patch('beta.server.ImageWorker.render',side_effect=render),patch.object(self.engine,'close'):
            result=self.post(endpoint,json={'prompt':'Make it blue','reference':item['id'],'region':region})
        self.assertEqual(result.status_code,200,result.text)

    def test_brush_edit_validates_mask_and_forwards_it(self):
        key=self.chat()
        image=io.BytesIO()
        Image.new('RGB',(40,30),'red').save(image,'PNG')
        item=self.post(f'/api/chats/{key}/attachments',files={'file':('red.png',image.getvalue(),'image/png')}).json()
        endpoint=f'/api/chats/{key}/create-image'
        invalid=self.post(endpoint,json={'prompt':'Edit this','reference':item['id'],'mask':'bad'})
        self.assertEqual(invalid.status_code,422)
        mask_image=Image.new('RGBA',(40,30))
        mask_image.putpixel((20,15),(52,152,255,255))
        buffer=io.BytesIO()
        mask_image.save(buffer,format='PNG')
        mask='data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode()
        missing=self.post(endpoint,json={'prompt':'Edit this','mask':mask})
        self.assertEqual(missing.status_code,422)
        async def render(request):
            self.assertEqual(request['mask'],mask)
            self.assertIsNone(request['region'])
            self.assertEqual(request['edge_blend'],75)
            Image.new('RGB',(40,30),'blue').save(request['output'])
        with patch('beta.server.ImageWorker.render',side_effect=render),patch.object(self.engine,'close'):
            result=self.post(endpoint,json={'prompt':'Edit this','reference':item['id'],'mask':mask,'edge_blend':75})
        self.assertEqual(result.status_code,200,result.text)

    def test_contextual_image_edit_keeps_reference_and_restores_requested_atmosphere(self):
        key=self.chat()
        image=io.BytesIO()
        Image.new('RGB',(40,30),'red').save(image,'PNG')
        item=self.post(f'/api/chats/{key}/attachments',files={'file':('red.png',image.getvalue(),'image/png')}).json()
        store=self.app.state.store
        store.add(key,'user','',[item['id']])
        store.add(key,'user','endulge ur self on having it having atmoshere of it being dark rainy and foggy')
        store.add(key,'assistant','I can describe the lighting.')
        async def render(request):
            self.assertIn('dark rainy and foggy',request['prompt'])
            self.assertEqual(Path(request['reference']).read_bytes(),image.getvalue())
            Image.new('RGB',(40,30),'blue').save(request['output'])
        with patch('beta.server.ImageWorker.render',side_effect=render),patch.object(self.engine,'close'):
            result=self.post(f'/api/chats/{key}/create-image',json={
                'prompt':'make it with that then','context_reference':True,'reference_required':True})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['reference_used'],item['id'])

    def test_image_edit_cannot_claim_a_result_without_an_output_file(self):
        key=self.chat()
        image=io.BytesIO()
        Image.new('RGB',(40,30),'red').save(image,'PNG')
        item=self.post(f'/api/chats/{key}/attachments',files={'file':('red.png',image.getvalue(),'image/png')}).json()
        store=self.app.state.store
        store.add(key,'user','',[item['id']])
        store.add(key,'user','make it darker and add lights in the background')
        with patch.object(UpstreamHandler,'reply_chunks',['Here is the image with a darker version.',' The image has been adjusted.']):
            response=self.post(f'/api/chats/{key}/send',json={'text':'do it'})
        self.assertNotIn('Here is the image',response.text)
        self.assertIn('event: error',response.text)
        self.assertIn('did not return an image',response.text)
        self.assertEqual(store.messages(key)[-1]['status'],'error')

        async def render(request):
            self.assertIn('make it darker and add lights in the background',request['prompt'])
            self.assertEqual(Path(request['reference']).read_bytes(),image.getvalue())
            Image.new('RGB',(40,30),'maroon').save(request['output'])
        with patch('beta.server.ImageWorker.render',side_effect=render),patch.object(self.engine,'close'):
            rendered=self.post(f'/api/chats/{key}/create-image',json={
                'prompt':'do it','reference':item['id'],'reference_required':True})
        self.assertEqual(rendered.status_code,200,rendered.text)
        self.assertEqual(rendered.json()['reference_used'],item['id'])
        self.assertEqual(self.client.get(rendered.json()['url']).content[:8],b'\x89PNG\r\n\x1a\n')
        self.assertIn('event: done',self.post(f'/api/chats/{key}/send',json={'text':'What do you see in the photo?'}).text)

    def test_chat_after_image_only_sends_vision_for_relevant_followups(self):
        key=self.chat()
        store=self.app.state.store
        path=store.uploads/'generated.png'
        Image.new('RGB',(32,32)).save(path)
        parts,_=media.prepare(path,'Generated image.png','image')
        path.with_suffix('.png.parts.json').write_text(json.dumps(parts),encoding='utf-8')
        item=store.attach(key,'Generated image.png','image','image/png',path,path.stat().st_size,'')
        store.add(key,'user','Make me a sky shot image of New York City')
        store.add(key,'assistant','',[item['id']])
        for text,wants_image in [('So how are you doing',False),('What do you see in the photo?',True)]:
            response=self.post(f'/api/chats/{key}/send',json={'text':text})
            self.assertIn('event: done',response.text)
            payload=json.dumps(UpstreamHandler.last_request['messages'])
            self.assertEqual('data:image/jpeg;base64,' in payload,wants_image)

    def test_temporary_generated_images_stay_in_session_storage(self):
        folder=Path(self.temp.name)/'Image exports'
        self.client.put('/api/image-output',headers=self.headers,json={'folder':str(folder)})
        key=self.post('/api/chats',json={'temporary':True}).json()['id']

        async def render(request):
            Image.new('RGB',(32,32)).save(request['output'])

        with patch('beta.server.ImageWorker.render',side_effect=render),patch.object(self.engine,'close'):
            response=self.post(f'/api/chats/{key}/create-image',json={'prompt':'A sunset'})
        self.assertEqual(response.status_code,200,response.text)
        item=response.json()
        self.assertEqual(self.client.get(item['url']).status_code,200)
        store=self.app.state.store
        original=Path(store.attachment(item['id'],private=True)['path'])
        self.assertEqual(original.parent,store.temporary.uploads)
        self.assertEqual(self.client.get('/api/chats').json(),[])
        self.assertEqual(self.client.get('/api/generated-images').json(),[])
        self.assertEqual(list(folder.iterdir()),[])

    def test_current_playback_context_uses_fresh_selected_source_and_excludes_temporary_chat(self):
        snapshots=[{'active':True,'current':'video','sessions':[
            {'id':'video','app_id':'browser','title':'Fixture video','artist':'Fixture channel','source':'Chrome','kind':'media','playing':True,'status':'Playing'},
            {'id':'song-new','app_id':'music','title':'New fixture song','artist':'Fixture artist','source':'Supersonic','kind':'music','playing':True,'status':'Playing'}]}]
        calls=[]
        def reader(*args):calls.append(args);return snapshots[-1]
        self.app.state.media_request=reader;key=self.chat()
        self.post(f'/api/chats/{key}/send',json={'text':'How is this song?','media_source':'music','media_session_id':'song-old'})
        contexts=[m['content'] for m in UpstreamHandler.last_request['messages'] if 'V6 current playback context' in str(m.get('content'))]
        self.assertEqual(len(contexts),1);self.assertIn('New fixture song',contexts[0]);self.assertIn('Fixture video',contexts[0])
        self.assertLess(contexts[0].index('New fixture song'),contexts[0].index('Fixture video'))
        self.assertNotIn('artwork',contexts[0]);self.assertIn('metadata only',contexts[0])
        snapshots.append({'active':False,'sessions':[],'current':None})
        self.post(f'/api/chats/{key}/send',json={'text':'What is playing now?'})
        latest=json.dumps(UpstreamHandler.last_request['messages']);self.assertNotIn('New fixture song',latest)
        self.assertIn('active_sessions',latest);self.assertEqual(latest.count('V6 current playback context'),1)
        before=len(calls);temporary=self.post('/api/chats',json={'temporary':True}).json()['id']
        self.post(f'/api/chats/{temporary}/send',json={'text':'What is playing?'})
        self.assertEqual(len(calls),before);self.assertNotIn('V6 current playback context',json.dumps(UpstreamHandler.last_request))

    def test_broad_factual_answer_guidance_is_in_the_request(self):
        key=self.chat();self.post(f'/api/chats/{key}/send',json={'text':'Tell me every Samsung flagship and main features of each generation'})
        policy=UpstreamHandler.last_request['messages'][0]['content']
        self.assertIn('substantive overview',policy);self.assertIn('Do not invent models',policy)

    def test_local_session_and_cross_origin_guards(self):
        fresh=TestClient(self.app)
        self.assertEqual(fresh.get('/api/chats').status_code,401)
        self.assertEqual(self.client.post('/api/chats').status_code,403)
        self.assertEqual(self.client.post('/api/chats',headers={**self.headers,'Origin':'https://outside.example'}).status_code,403)
        self.assertEqual(self.client.get('/api/status').status_code,200)
        self.assertNotIn('fixture-secret',self.client.get('/api/status').text)

    def test_chat_rename_and_persistence(self):
        key=self.chat()
        response=self.client.patch('/api/chats/'+key,headers=self.headers,json={'title':'My project'})
        self.assertEqual(response.json()['title'],'My project')
        reopened=Store(self.temp.name);self.assertEqual(reopened.chat(key)['title'],'My project')
        self.assertEqual(self.client.delete('/api/chats/'+key,headers=self.headers).status_code,200)
        self.assertEqual(self.client.get('/api/chats/'+key).status_code,404)

    def test_temporary_chat_stays_out_of_saved_history_and_disables_tools(self):
        self.chat()
        temporary=self.post('/api/chats',json={'temporary':True}).json()
        key=temporary['id'];self.assertTrue(temporary['temporary'])
        response=self.post(f'/api/chats/{key}/send',json={'text':'temporary-only-sentinel-59391','mode':'agent'})
        self.assertIn('event: done',response.text)
        self.assertTrue(UpstreamHandler.last_request['v6_temporary'])
        self.assertEqual(UpstreamHandler.last_request['v6_mode'],'chat')
        self.assertEqual(self.client.get('/api/chats').json(),[])
        self.assertEqual(len(self.client.get('/api/chats/'+key).json()['messages']),2)
        with self.app.state.store.saved.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM messages').fetchone()[0],0)

    def test_unsent_chats_are_hidden_and_discard_preserves_submitted_messages(self):
        draft=self.chat()
        attachment=self.post(f'/api/chats/{draft}/attachments',files={'file':('unsent.txt',b'draft','text/plain')}).json()
        path=Path(self.app.state.store.attachment(attachment['id'],draft,private=True)['path'])
        self.assertTrue(path.exists())
        self.assertEqual(self.client.get('/api/chats').json(),[])
        self.assertEqual(self.client.get('/api/chat-search',params={'q':'New chat'}).json(),[])
        self.assertTrue(self.post(f'/api/chats/{draft}/discard-empty').json()['discarded'])
        self.assertFalse(path.exists())
        self.assertEqual(self.client.get(f'/api/chats/{draft}').status_code,404)
        sent=self.chat()
        self.app.state.store.add(sent,'user','Keep this chat')
        self.assertEqual([chat['id'] for chat in self.client.get('/api/chats').json()],[sent])
        self.assertFalse(self.post(f'/api/chats/{sent}/discard-empty').json()['discarded'])

    def test_temporary_attachments_use_session_scratch(self):
        key=self.post('/api/chats',json={'temporary':True}).json()['id']
        result=self.post(f'/api/chats/{key}/attachments',files={'file':('test.txt',b'session attachment','text/plain')}).json()
        path=Path(self.app.state.store.attachment(result['id'],private=True)['path'])
        self.assertFalse(path.is_relative_to(self.temp.name))
        self.assertTrue(path.is_relative_to(self.app.state.store.temporary.root))
        self.assertFalse((self.app.state.store.temporary.root/'chats.sqlite3').exists())

    def test_actual_sse_proxy_and_saved_final_answer(self):
        key=self.chat();response=self.post(f'/api/chats/{key}/send',json={'text':'A test question','attachments':[]})
        self.assertEqual(response.status_code,200)
        self.assertIn('event: delta',response.text);self.assertIn('event: done',response.text)
        messages=self.client.get('/api/chats/'+key).json()['messages']
        self.assertEqual(len(messages),2);self.assertEqual(messages[-1]['status'],'complete')
        self.assertIn('not a V6 model',messages[-1]['text'])
        self.assertTrue(UpstreamHandler.last_request['stream'])
        self.assertEqual(UpstreamHandler.last_request['v6_mode'],'agent')
        self.assertIn('Use tools when needed',UpstreamHandler.last_request['messages'][0]['content'])

    def test_saved_chat_uses_tools_even_with_legacy_chat_mode(self):
        key=self.chat()
        self.post(f'/api/chats/{key}/send',json={'text':'A test question','mode':'chat'})
        self.assertEqual(UpstreamHandler.last_request['v6_mode'],'agent')

    def test_text_model_rejects_media_before_recording_turn(self):
        self.engine.model=dict(id='text-model',name='Text model',media=False)
        key=self.chat();image=io.BytesIO();Image.new('RGB',(10,10),'red').save(image,'PNG')
        item=self.post(f'/api/chats/{key}/attachments',files={'file':('test.png',image.getvalue(),'image/png')}).json()
        result=self.post(f'/api/chats/{key}/send',json={'text':'Describe this','attachments':[item['id']]})
        self.assertEqual(result.status_code,400)
        self.assertIn('supports text',result.json()['detail'])
        self.assertEqual(self.client.get('/api/chats/'+key).json()['messages'],[])

    def test_image_upload_reaches_model_and_cannot_cross_chats(self):
        key=self.chat();other=self.chat();image=io.BytesIO();Image.new('RGB',(40,30),'red').save(image,'PNG')
        uploaded=self.post(f'/api/chats/{key}/attachments',files={'file':('red.png',image.getvalue(),'image/png')})
        self.assertEqual(uploaded.status_code,200);item=uploaded.json()
        self.assertNotIn('path',item)
        self.assertEqual(self.post(f'/api/chats/{other}/send',json={'text':'look','attachments':[item['id']]}).status_code,404)
        sent=self.post(f'/api/chats/{key}/send',json={'text':'What color?','attachments':[item['id']]})
        self.assertEqual(sent.status_code,200)
        parts=UpstreamHandler.last_request['messages'][-1]['content']
        self.assertTrue(any(p['type']=='image_url' for p in parts))
        self.assertEqual(self.client.get(item['url']).headers['content-type'],'image/png')

    def test_uploaded_html_is_downloaded_as_text_not_executed(self):
        key=self.chat();item=self.post(f'/api/chats/{key}/attachments',files={'file':('example.html',b'<script>alert(1)</script>','text/html')}).json()
        response=self.client.get(item['url'])
        self.assertIn('text/plain',response.headers['content-type']);self.assertIn('attachment',response.headers['content-disposition'])

    def test_invalid_attachment_is_rejected(self):
        key=self.chat()
        self.assertEqual(self.post(f'/api/chats/{key}/attachments',files={'file':('not.exe',b'bad','application/octet-stream')}).status_code,400)
        self.assertEqual(self.post(f'/api/chats/{key}/attachments',files={'file':('bad.png',b'bad','image/png')}).status_code,400)

    def test_large_text_file_has_bounded_prompt_preview_and_full_download(self):
        key=self.chat();text=('Long document café.\n'*12000)+'END-OF-LARGE-FILE-7391'
        uploaded=self.post(f'/api/chats/{key}/attachments',files={'file':('large.txt',text.encode('utf-8'),'text/plain')})
        self.assertEqual(uploaded.status_code,200,uploaded.text)
        item=uploaded.json();self.assertIn('context limit',item['note'])
        sent=self.post(f'/api/chats/{key}/send',json={'text':'Inspect the attached file','attachments':[item['id']]})
        self.assertIn('event: done',sent.text)
        user=next(m for m in reversed(UpstreamHandler.last_request['messages']) if m['role']=='user')
        attachment=next(p['text'] for p in user['content'] if p['type']=='text' and p['text'].startswith('Attachment large.txt:'))
        self.assertTrue(attachment.startswith('Attachment large.txt:\n'+text[:3500]))
        self.assertIn('offset 3500',attachment)
        self.assertNotIn('END-OF-LARGE-FILE-7391',attachment)
        downloaded=self.client.get('/api/attachments/'+item['id']);self.assertEqual(downloaded.content,text.encode('utf-8'))

    def test_oversized_text_rejection_cleans_up_upload(self):
        key=self.chat();folder=self.app.state.store.for_chat(key).uploads;before=set(folder.iterdir())
        with patch.object(media,'MAX_ATTACHMENT_BYTES',16):
            result=self.post(f'/api/chats/{key}/attachments',files={'file':('too-large.txt',b'x'*17,'text/plain')})
        self.assertEqual(result.status_code,400);self.assertEqual(set(folder.iterdir()),before)

    def test_error_reply_is_not_claimed_complete(self):
        async def unavailable():raise RuntimeError('fixture unavailable')
        with patch.object(self.engine,'ensure_ready',side_effect=unavailable):
            key=self.chat();response=self.post(f'/api/chats/{key}/send',json={'text':'Hi'})
        self.assertIn('event: error',response.text)
        self.assertEqual(self.client.get('/api/chats/'+key).json()['messages'][-1]['status'],'error')

    def test_retry_preserves_failed_reply_without_duplicating_user_message(self):
        key=self.chat()
        async def unavailable():raise RuntimeError('fixture unavailable')
        with patch.object(self.engine,'ensure_ready',side_effect=unavailable):
            self.post(f'/api/chats/{key}/send',json={'text':'Retry this question'})
        response=self.post(f'/api/chats/{key}/send',json={'retry':True})
        self.assertIn('event: done',response.text)
        messages=self.client.get('/api/chats/'+key).json()['messages']
        self.assertEqual([m['role'] for m in messages],['user','assistant','assistant'])
        self.assertEqual([m['status'] for m in messages],['complete','error','complete'])
        self.assertEqual(messages[0]['text'],'Retry this question')
        self.assertEqual(sum(m['role']=='user' for m in UpstreamHandler.last_request['messages']),1)

    def test_retry_finishes_second_file_without_rewriting_verified_first_file(self):
        from helpers import task_runtime
        from test_action_observation import block
        from test_agentic_reliability import api_namespace
        from tools.file_management import execute_manage_files

        root = Path(self.temp.name)
        first, second = (str(root / name) for name in ('first.txt', 'second.txt'))
        contents = {first: 'first result\n', second: 'second result\n'}
        writes = []
        first_verified = threading.Event()
        release_first = threading.Event()
        attempts = []
        def clear_fixture_tasks():
            with task_runtime.LOCK:
                for attempt in attempts:
                    task_runtime.TASKS.pop(attempt, None)
        self.addCleanup(clear_fixture_tasks)

        def run_file_tool(name, args):
            action, path = args['action'], args['path']
            if name != 'file_management' or action not in ('read', 'write') or path not in contents:
                raise AssertionError(f'Unexpected fixture tool call: {name}, {args}')
            if action == 'write':
                writes.append(path)
            return task_runtime.tracked(name, args, lambda: execute_manage_files(args))

        api = api_namespace(iter(()), run_file_tool)
        api['registered_tools'] = {'file_management': {'arguments': 'action: read|write\npath: text\ncontent: text'}}

        def generate(*, messages, **kwargs):
            task = task_runtime.CURRENT.get()
            written = [event['path'] for event in task.snapshot()['events'] if event['kind'] == 'verified_file']
            if task.id == attempts[0]:
                path = first if not written else second
                if written:
                    first_verified.set()
                    if not release_first.wait(10):
                        raise RuntimeError('Timed out waiting for the fixture to stop the first attempt')
            elif second in written:
                return iter([{'choices': [{'delta': {'content': 'Both files are ready.'}}]}])
            else:
                recovery = next((m['content'] for m in messages
                                 if m['role'] == 'system' and m['content'].startswith('Retry recovery')), '')
                matched = json.dumps(first, ensure_ascii=False) + ': "matched"' in recovery
                path = second if first in written or matched else first
            return iter([{'choices': [{'delta': {'content': block(action='write', path=path, content=contents[path])}}]}])

        api['_llm'].create_chat_completion = generate

        class RetryUpstream(UpstreamHandler):
            _authenticated = lambda self: self.headers.get('Authorization') == 'Bearer fixture-secret'
            _extract_last_user_query = api['_extract_last_user_query']
            _prepare_agentic_messages = api['_prepare_agentic_messages']
            _execute_agentic_step_tools = api['_execute_agentic_step_tools']

            def do_GET(self):
                task_runtime.handle(self, 'GET')

            def do_POST(self):
                if task_runtime.handle(self, 'POST'):
                    return
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                with task_runtime.request_scope(self):
                    attempts.append(task_runtime.CURRENT.get().id)
                    try:
                        api['_stream_agentic_turn'](self, body['messages'], 0.0, 256, 'fixture', 0)
                    except task_runtime.TaskCancelled:
                        pass

        self.engine.server.RequestHandlerClass = RetryUpstream
        key = self.chat()
        endpoint = f'/api/chats/{key}/send'
        with patch.dict(os.environ, {'V6_AGENT_DATA_ROOT': str(root)}), ThreadPoolExecutor() as executor:
            initial = executor.submit(self.post, endpoint, json={'text': f'Save two text files at {first} and {second}.'})
            try:
                self.assertTrue(first_verified.wait(10), 'The first write was never verified')
                self.assertEqual(Path(first).read_bytes(), contents[first].encode())
                self.assertFalse(Path(second).exists())
                stop = self.post(f'/api/tasks/{attempts[0]}/cancel')
                self.assertEqual(stop.status_code, 200, stop.text)
                self.assertEqual(stop.json()['state'], 'stopping')
            finally:
                release_first.set()
            initial.result(timeout=10)
            self.assertEqual(writes, [first])
            result = self.post(endpoint, json={'retry': True})
        self.assertIn('event: done', result.text)
        self.assertEqual(writes, [first, second])
        self.assertEqual({path: Path(path).read_bytes() for path in contents},
                         {path: value.encode() for path, value in contents.items()})
        chat = self.client.get(f'/api/chats/{key}').json()
        self.assertEqual([m['role'] for m in chat['messages']], ['user', 'assistant', 'assistant'])
        self.assertEqual(chat['messages'][-1]['status'], 'complete')

    def test_retry_rejects_completed_reply_or_changed_source(self):
        key=self.chat()
        self.assertEqual(self.post(f'/api/chats/{key}/send',json={'retry':True}).status_code,409)
        self.post(f'/api/chats/{key}/send',json={'text':'Hello'})
        self.assertEqual(self.post(f'/api/chats/{key}/send',json={'retry':True}).status_code,409)
        self.assertEqual(self.post(f'/api/chats/{key}/send',json={'retry':True,'text':'Different question'}).status_code,400)

    def test_voice_routes_use_local_helpers_and_remove_capture(self):
        import numpy as np
        helper=type('Voice',(),{})();helper.transcribe_audio=lambda *args:'Hello from the microphone'
        def synth(text,path):Path(path).write_bytes(b'RIFF fixture')
        helper.synthesize_to_file=synth;helper.configure=lambda *args:None
        from helpers import voice_helpers
        with patch.object(voice_helpers,'transcribe_audio',side_effect=helper.transcribe_audio), \
             patch.object(voice_helpers,'synthesize_to_file',side_effect=synth),patch.object(media,'decode_audio',return_value=np.ones(1600,dtype='float32').tobytes()):
            result=self.post('/api/voice/transcribe',files={'file':('capture.webm',b'fixture','audio/webm')})
            self.assertEqual(result.json()['text'],'Hello from the microphone')
            spoken=self.post('/api/voice/speak',json={'text':'Hello'})
            self.assertEqual(self.client.get(spoken.json()['url']).status_code,200)
        self.assertEqual(list((Path(self.temp.name)/'speech').glob('*.capture')),[])


class MediaTests(unittest.TestCase):
    def test_audio_protocol_and_bounded_clip(self):
        with patch.object(media,'decode_audio',return_value=b'\0'*64000):
            parts,note=media.prepare('test.wav','test.wav','audio')
        data=parts[-1]['image_url']['url'].split(',',1)[1]
        self.assertTrue(base64.b64decode(data).startswith(b'RAW_AUDIO_FLOATS:'))
        self.assertIn('60 seconds',note)

    def test_video_samples_real_frames(self):
        import cv2,numpy as np
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'clip.avi';writer=cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*'MJPG'),5,(64,48))
            for i in range(10):writer.write(np.full((48,64,3),i*20,dtype='uint8'))
            writer.release();parts,note=media.prepare(path,'clip.avi','video')
            self.assertEqual(sum(p['type']=='image_url' for p in parts),6)
            self.assertIn('audio track is not included',note)


if __name__=='__main__': unittest.main()
