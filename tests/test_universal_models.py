import asyncio
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import AsyncMock,Mock,patch
from beta.models import ModelCatalog
from beta.engine import Engine
from beta.appearance import Appearance
from helpers.mtp_backend import ManagedServer,MtpBackend,BackendUnavailable
from fastapi.testclient import TestClient
from beta.server import create_app


def gguf(path,arch='qwen3',**extra):
    values={'general.architecture':arch,arch+'.context_length':32768,arch+'.block_count':4,
            arch+'.attention.head_count_kv':2,arch+'.attention.key_length':64,arch+'.attention.value_length':64,**extra}
    def string(value):
        raw=value.encode();return struct.pack('<Q',len(raw))+raw
    data=b'GGUF'+struct.pack('<IQQ',3,0,len(values))
    for key,value in values.items():data+=string(key)+(struct.pack('<I',8)+string(value) if isinstance(value,str) else struct.pack('<II',4,value))
    path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)


class UniversalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.model=self.root/'models/qwen.gguf';self.projector=self.root/'models/mmproj-qwen.gguf';self.draft=self.root/'models/mtp-qwen.gguf'
        gguf(self.model);gguf(self.projector,'clip');gguf(self.draft,'qwen3')
        self.catalog=ModelCatalog(self.root,self.root/'settings.json');self.item=self.catalog.current()
        self.options=dict(family='auto',projector=str(self.projector),audio=False,speculation='draft-simple',draft=str(self.draft),draft_tokens=3,reasoning='auto')

    def test_per_model_projector_draft_and_context_persist_independently(self):
        item=self.catalog.set_options(self.item['id'],self.options)
        self.catalog.set_context(item['id'],8192)
        restored=ModelCatalog(self.root,self.root/'settings.json').current()
        self.assertEqual(restored['options'],self.options);self.assertEqual(restored['inputs'],['text','image','video'])
        self.assertEqual(self.catalog.context_info(item['id'])['selected'],8192)
        self.assertEqual([a['kind'] for a in self.catalog.asset_items()].count('projector'),1)

    def test_missing_or_wrong_files_and_missing_mtp_heads_rejected(self):
        for changes in ({'projector':str(self.model)},{'projector':str(self.draft)},{'draft':'missing.gguf'},
                        {'speculation':'draft-mtp','draft':''},{'projector':'','audio':True}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.catalog.set_options(self.item['id'],dict(self.options,**changes))

    def test_known_projector_dimension_mismatch_rejected_before_model_load(self):
        gguf(self.model,**{'qwen3.embedding_length':1536})
        gguf(self.projector,'clip',**{'clip.vision.projection_dim':3840})
        with self.assertRaisesRegex(ValueError,'output size'):self.catalog.set_options(self.item['id'],self.options)

    def test_builtin_mtp_and_text_only_are_valid_separate_setups(self):
        gguf(self.model,**{'qwen3.nextn_predict_layers':1})
        item=self.catalog.set_options(self.item['id'],dict(self.options,speculation='draft-mtp',draft=''))
        self.assertTrue(item['builtin_mtp'])
        item=self.catalog.set_options(item['id'],dict(self.options,projector='',speculation='none',draft=''))
        self.assertEqual(item['inputs'],['text']);self.assertFalse(item['media'])

    def test_backend_command_uses_selected_files_and_can_run_without_a_draft(self):
        exe=self.root/'runtime/mtp/llama-server.exe';exe.parent.mkdir(parents=True);exe.touch()
        hardware=dict(n_ctx=8192,n_gpu_layers=-1,n_batch=2048,n_ubatch=512)
        for mode in ('none','draft-simple','draft-mtp'):
            settings=dict(spec_type=mode,draft_model=str(self.draft),generic=True,reasoning='auto')
            command=ManagedServer(self.root,settings,self.model,self.projector,hardware).command()
            self.assertEqual(command[command.index('--spec-type')+1],mode)
            self.assertEqual(command[command.index('--mmproj')+1],str(self.projector))
            self.assertEqual('-md' in command,mode!='none')
        command=ManagedServer(self.root,dict(spec_type='draft-mtp',draft_model='',generic=True),self.model,'',hardware).command()
        self.assertNotIn('-md',command)

    def test_generic_backend_never_falls_back_to_gemma_on_failure(self):
        server=Mock();server.start.side_effect=RuntimeError('load failed');fallback=Mock()
        with self.assertRaises(BackendUnavailable):MtpBackend(self.root,dict(enabled=True,generic=True,require_native=True),'qwen','projector',{},fallback,server=server)
        fallback.assert_not_called();server.stop.assert_called()

    def test_model_setup_closes_only_selected_model_and_passes_runtime_options(self):
        with patch.dict('os.environ',{},clear=True):engine=Engine()
        engine.catalog=self.catalog;engine.close=AsyncMock()
        engine.loaded_model_id=self.item['id']
        asyncio.run(engine.set_options(self.item['id'],self.options));engine.close.assert_awaited_once()
        with patch.object(engine,'training_running',return_value=False),patch('beta.engine.subprocess.Popen') as launch:
            asyncio.run(engine.start());env=launch.call_args.kwargs['env']
            self.assertEqual(json.loads(env['V6_API_MODEL_OPTIONS']),self.options)
        engine.log.close()

    def test_accents_persist_without_resetting_theme_and_old_files_migrate(self):
        look=Appearance(self.root);look.set('black');look.set(accent='violet')
        self.assertEqual((look.get()['theme'],look.get()['accent']),('black','violet'))
        look.set('light');self.assertEqual(look.get()['accent'],'violet')
        with self.assertRaises(ValueError):look.set(accent='arbitrary-css')

    def test_generic_vision_uses_own_backend_media_count(self):
        server=Mock();transport=Mock();transport.json.return_value={'usage':{'prompt_tokens':700}}
        backend=MtpBackend(self.root,dict(enabled=True,generic=True,require_native=True),'qwen','projector',{},Mock(),server=server,transport=transport)
        try:
            count=backend.count_chat_tokens([dict(role='user',content=[dict(type='image_url',image_url={'url':'data:image/png;base64,QQ=='})])])
            self.assertEqual(count,700);self.assertIsNone(backend._token_model)
            self.assertEqual(transport.json.call_args.args[0],'/v1/chat/completions')
        finally:backend.close()

    def test_unknown_compressed_cache_is_not_rated_as_fitting(self):
        from helpers.model_context import context_info
        gguf(self.model,'deepseek2',**{'deepseek2.attention.kv_lora_rank':512})
        item=self.catalog.current()
        with patch('helpers.model_context.gpu_memory',return_value=16):info=context_info(item,self.root)
        self.assertTrue(all(c['rating']=='unknown' and c['vram_gib'] is None for c in info['choices']))

    def test_setup_and_accent_api_validation_and_persistence(self):
        with patch.dict('os.environ',{},clear=True):engine=Engine()
        engine.catalog=self.catalog;engine.close=AsyncMock();engine.status=AsyncMock(return_value={'state':'offline'})
        with TestClient(create_app(self.root/'ui',engine)) as client:
            self.assertEqual(client.get('/api/models/assets').status_code,401);client.get('/');headers={'X-V6-Beta':'1'}
            body=dict(id=self.item['id'],**self.options)
            self.assertEqual(client.post('/api/models/options',json=body).status_code,403)
            self.assertEqual(client.post('/api/models/options',json=body,headers=headers).status_code,200)
            self.assertEqual(client.post('/api/models/options',json=dict(body,speculation='made-up'),headers=headers).status_code,422)
            self.assertEqual(client.post('/api/appearance',json={'accent':'blue'},headers=headers).json()['accent'],'blue')
            self.assertIn('data-accent="blue"',client.get('/').text)
