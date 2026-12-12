import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from PIL import Image
from beta.models import HAUHAU_MODEL, HAUHAU_MODELS, HAUHAU_PROJECTOR, MINI_MODEL, MINI_PROJECTOR, ModelCatalog
from beta.engine import Engine
from beta.server import create_app


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);(self.root/'models').mkdir()
        for name in ('gemma-4-12b-it-Q4_K_M.gguf','other.gguf','mmproj-BF16.gguf','mtp-draft.gguf'):
            (self.root/'models'/name).write_bytes(b'GGUFfixture')
        self.catalog=ModelCatalog(self.root,self.root/'settings.json')

    def test_inventory_excludes_projectors_and_persists_selection(self):
        self.assertEqual(len(self.catalog.items()),2)
        self.assertTrue(self.catalog.current()['default'])
        other=next(m for m in self.catalog.items() if not m['default'])
        self.catalog.select(other['id'])
        self.assertEqual(ModelCatalog(self.root,self.root/'settings.json').current()['id'],other['id'])

    def test_removal_hides_scanned_model_and_registering_restores_it(self):
        model=self.catalog.current()
        self.catalog.select(model['id'])
        self.catalog.note_use(model['id'])
        self.catalog.remove(model['id'])
        restored=ModelCatalog(self.root,self.root/'settings.json')
        self.assertTrue(Path(model['path']).is_file())
        self.assertNotIn(model['id'],[item['id'] for item in restored.items()])
        self.assertNotIn(model['id'],restored.recent)
        self.assertNotEqual(restored.current()['id'],model['id'])
        restored.register(model['path'])
        self.assertEqual(restored.get(model['id'])['path'],model['path'])

    def test_registration_validation_and_missing_model(self):
        path=self.root/'custom.gguf';path.write_bytes(b'GGUFfixture')
        self.assertEqual(self.catalog.register(str(path))['path'],str(path))
        path.write_bytes(b'not gguf')
        with self.assertRaises(ValueError):self.catalog.register(str(path))
        with self.assertRaises(ValueError):self.catalog.select('missing')
        with self.assertRaises(ValueError):self.catalog.register(str(self.root/'models/mmproj-BF16.gguf'))

    def test_flux_text_encoder_is_excluded_from_chat_models_and_assets(self):
        encoder=self.root/'models/flux2-klein-4b-uncensored-q4_k_m.gguf'
        encoder.write_bytes(b'GGUFfixture')
        self.assertNotIn(str(encoder),[item['path'] for item in self.catalog.items()])
        self.assertNotIn(str(encoder),[item['path'] for item in self.catalog.asset_items()])
        with self.assertRaisesRegex(ValueError,'AI images'):self.catalog.register(encoder)

    def test_hauhau_model_is_optional_and_uses_matching_projector(self):
        folder=self.root/HAUHAU_MODELS
        folder.mkdir()
        model=folder/HAUHAU_MODEL
        projector=folder/HAUHAU_PROJECTOR
        model.write_bytes(b'GGUFfixture')
        projector.write_bytes(b'GGUFfixture')
        def metadata(path):
            if path==projector:
                return {'general.architecture':'clip','clip.vision.projection_dim':3840,
                        'clip.has_audio_encoder':True,'clip.audio.projection_dim':3840}
            return {'general.architecture':'gemma4','gemma4.embedding_length':3840}
        with patch('helpers.model_context.metadata',side_effect=metadata):
            item=next(item for item in self.catalog.items() if item['path']==str(model))
            self.assertEqual(item['options']['projector'],str(projector))
            self.assertIn('image',item['inputs'])
            self.assertIn('audio',item['inputs'])
            self.assertTrue(self.catalog.current()['default'])

    def test_mini_recovers_a_mismatched_saved_projector_and_respects_text_only(self):
        mini=self.root/MINI_MODEL
        mini.parent.mkdir()
        projector=mini.with_name(MINI_PROJECTOR)
        wrong=mini.with_name('mmproj-BF16.gguf')
        for path in (mini,projector,wrong):path.write_bytes(b'GGUFfixture')
        def metadata(path):
            if Path(path)==projector:return {'general.architecture':'clip','clip.vision.projection_dim':1536}
            if Path(path)==wrong:return {'general.architecture':'clip','clip.vision.projection_dim':3840}
            return {'general.architecture':'gemma4','gemma4.embedding_length':1536}
        with patch('helpers.model_context.metadata',side_effect=metadata):
            item=self.catalog.instant_model()
            self.catalog.options[item['id']]=dict(projector=str(wrong),audio=True)
            item=self.catalog.instant_model()
            self.assertEqual(item['options']['projector'],str(projector))
            self.assertEqual(item['inputs'],['text','image','video'])
            self.catalog.options[item['id']]=dict(projector='',audio=False)
            self.assertEqual(self.catalog.instant_model()['inputs'],['text'])

    def engine(self):
        with patch.dict('os.environ',{},clear=True):engine=Engine()
        engine.catalog=self.catalog;return engine

    def test_image_render_status_uses_current_shared_model_name(self):
        mini=self.root/MINI_MODEL
        mini.parent.mkdir()
        mini.write_bytes(b'GGUFfixture')
        model=self.catalog.instant_model()
        engine=self.engine()
        app=create_app(self.root/'beta',engine)
        self.addCleanup(app.state.store.close)
        client=TestClient(app)
        client.get('/')
        headers={'x-v6-beta':'1'}
        chat=client.post('/api/chats',headers=headers).json()['id']
        started,finish=threading.Event(),threading.Event()

        async def render(request):
            started.set()
            if not await asyncio.to_thread(finish.wait,10):raise RuntimeError('Render fixture timed out')
            Image.new('RGB',(32,32)).save(request['output'])
            return {'seconds':1}

        with patch.object(engine,'status',return_value={'state':'ready'}),patch.object(engine,'ensure_ready'), \
             patch.object(engine,'training_running',return_value=False),patch('beta.server.ImageWorker.render',side_effect=render), \
             ThreadPoolExecutor(max_workers=1) as pool:
            result=pool.submit(client.post,f'/api/chats/{chat}/create-image',headers=headers,json={'prompt':'A sky'})
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(client.get('/api/status').json()['image_chat_model'],model['original_name'])
                renamed=client.post('/api/models/rename',headers=headers,json={'id':model['id'],'name':'Small local chat'})
                self.assertEqual(renamed.status_code,200,renamed.text)
                self.assertEqual(client.get('/api/status').json()['image_chat_model'],'Small local chat')
            finally:
                finish.set()
            self.assertEqual(result.result(timeout=10).status_code,200)
            self.assertIsNone(client.get('/api/status').json()['image_chat_model'])

    def test_switch_stops_only_owned_engine_before_persisting(self):
        engine=self.engine();engine.close=AsyncMock();engine.url='http://127.0.0.1:12345'
        other=next(m for m in self.catalog.items() if not m['default'])
        asyncio.run(engine.select_model(other['id']))
        engine.close.assert_awaited_once();self.assertEqual(engine.url,'')
        self.assertEqual(engine.model['id'],other['id'])
        engine.external=True
        with self.assertRaises(RuntimeError):asyncio.run(engine.select_model(other['id']))

    def test_selected_model_passed_to_child_process(self):
        engine=self.engine();other=next(m for m in self.catalog.items() if not m['default'])
        self.catalog.select(other['id'])
        with patch.object(engine,'training_running',return_value=False),patch('beta.engine.subprocess.Popen') as launch:
            asyncio.run(engine.start())
            env=launch.call_args.kwargs['env']
            self.assertEqual(env['V6_API_MODEL_PATH'],other['path'])
            self.assertEqual(env['V6_API_MODEL_ID'],other['id'])
            self.assertEqual(env['V6_API_MODEL_DEFAULT'],'0')
        engine.log.close()

    def test_practice_context_override_does_not_change_chat_context(self):
        engine=self.engine()
        model=engine.catalog.current()
        original=engine.catalog.context_info(model['id'])['selected']
        with patch.object(engine,'training_running',return_value=False),patch('beta.engine.subprocess.Popen') as launch:
            asyncio.run(engine.start(model,context=4096))
            self.assertEqual(launch.call_args.kwargs['env']['V6_API_CONTEXT_TOKENS'],'4096')
            self.assertEqual(engine.loaded_context,4096)
        self.assertEqual(engine.catalog.context_info(model['id'])['selected'],original)
        engine.log.close()

    def test_model_routes_and_busy_selection(self):
        engine=self.engine();engine.close=AsyncMock();engine.status=AsyncMock(return_value={'state':'offline'})
        with TestClient(create_app(self.root/'chat-data',engine)) as client:
            client.get('/');headers={'X-V6-Beta':'1'}
            inventory=client.get('/api/models').json();self.assertEqual(len(inventory['models']),2)
            self.assertTrue(client.get('/api/status').json()['ui_capabilities']['native_tools'])
            other=next(m for m in inventory['models'] if not m['default'])
            self.assertEqual(client.post('/api/models/select',headers=headers,json={'id':other['id']}).status_code,200)
            self.assertEqual(client.get('/api/status').json()['model'],other['name'])
            self.assertEqual(client.post('/api/models/select',headers=headers,json={'id':'missing'}).status_code,400)
            self.assertEqual(client.post('/api/models/register',headers=headers,json={'path':'missing.gguf'}).status_code,400)

    def test_model_switch_rejects_live_reply_and_blocks_new_requests(self):
        engine=self.engine();engine.status=AsyncMock(return_value={'state':'offline'})
        import threading
        entered=threading.Event();release=threading.Event()
        async def slow_select(key):
            entered.set();await asyncio.to_thread(release.wait,5);return self.catalog.get(key)
        engine.select_model=slow_select;engine.close=AsyncMock()
        with TestClient(create_app(self.root/'chat-data',engine)) as client:
            client.get('/');headers={'X-V6-Beta':'1'}
            key=client.post('/api/chats',headers=headers).json()['id']
            item=self.catalog.current();result=[]
            worker=threading.Thread(target=lambda:result.append(client.post('/api/models/select',headers=headers,json={'id':item['id']})))
            worker.start();self.assertTrue(entered.wait(3))
            try:
                self.assertEqual(client.post(f'/api/chats/{key}/send',headers=headers,json={'text':'Hello'}).status_code,409)
                self.assertEqual(client.post('/api/engine/start',headers=headers).status_code,409)
                self.assertEqual(client.post('/api/models/select',headers=headers,json={'id':item['id']}).status_code,409)
            finally:release.set();worker.join(5)
            self.assertEqual(result[0].status_code,200)

    def test_model_switch_rejects_an_active_reply(self):
        import threading
        engine=self.engine();entered=threading.Event();release=threading.Event()
        async def pending():entered.set();await asyncio.to_thread(release.wait,5);raise RuntimeError('fixture stopped')
        engine.ensure_ready=pending;engine.close=AsyncMock()
        with TestClient(create_app(self.root/'chat-data',engine)) as client:
            client.get('/');headers={'X-V6-Beta':'1'}
            key=client.post('/api/chats',headers=headers).json()['id']
            worker=threading.Thread(target=lambda:client.post(f'/api/chats/{key}/send',headers=headers,json={'text':'Hello'}))
            worker.start();self.assertTrue(entered.wait(3))
            try:self.assertEqual(client.post('/api/models/select',headers=headers,json={'id':self.catalog.current()['id']}).status_code,409)
            finally:release.set();worker.join(5)
