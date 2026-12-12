import asyncio
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import AsyncMock,patch
from fastapi.testclient import TestClient
from beta.engine import Engine
from beta.models import ModelCatalog
from beta.server import create_app
from helpers.model_context import metadata,limits,context_info,validate_context,kv_bytes


def gguf(path,maximum=65536):
    def string(value):
        data=value.encode();return struct.pack('<Q',len(data))+data
    values={'general.architecture':'fixture','fixture.context_length':maximum,'fixture.block_count':4,
            'fixture.attention.head_count_kv':2,'fixture.attention.key_length':16,'fixture.attention.value_length':16}
    data=b'GGUF'+struct.pack('<IQQ',3,0,len(values))
    for key,value in values.items():
        data+=string(key)+(struct.pack('<I',8)+string(value) if isinstance(value,str) else struct.pack('<II',4,value))
    path.write_bytes(data)


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);(self.root/'models').mkdir();self.path=self.root/'models/model.gguf';gguf(self.path)
        with patch.dict('os.environ',{},clear=True):self.engine=Engine()
        self.engine.catalog=ModelCatalog(self.root,self.root/'preferences.json');self.engine.close=AsyncMock()
        self.model=self.engine.model

    def test_model_header_bounds_and_unknown_metadata(self):
        self.assertEqual(metadata(self.path)['fixture.context_length'],65536)
        self.assertEqual(limits(self.path)['minimum'],4096);self.assertEqual(limits(self.path)['maximum'],65536)
        with self.assertRaises(ValueError):validate_context(self.path,65537)
        with self.assertRaises(ValueError):validate_context(self.path,2048)
        with self.assertRaises(ValueError):validate_context(self.path,True)
        self.path.write_bytes(b'GGUFfixture');self.assertFalse(limits(self.path)['maximum_known'])

    def test_memory_estimate_changes_with_context_and_preserves_custom_value(self):
        item=dict(self.model,size=1024**3)
        with patch('helpers.model_context.gpu_memory',return_value=8):
            info=context_info(item,self.root,20000)
        self.assertEqual(info['selected'],20000);self.assertIn(20000,info['steps'])
        self.assertGreater(info['choices'][-1]['vram_gib'],info['choices'][0]['vram_gib'])
        self.assertEqual(info['recommended'],16384)

    def test_save_releases_current_engine_and_persists_per_model(self):
        asyncio.run(self.engine.set_context(self.model['id'],32768))
        self.engine.close.assert_awaited_once()
        self.assertEqual(ModelCatalog(self.root,self.root/'preferences.json').context_info(self.model['id'])['selected'],32768)
        asyncio.run(self.engine.set_context(self.model['id'],32768));self.assertEqual(self.engine.close.await_count,1)
        with self.assertRaises(ValueError):asyncio.run(self.engine.set_context(self.model['id'],999999))

    def test_hybrid_cache_and_draft_costs_are_not_a_fit_guarantee(self):
        data={'general.architecture':'hybrid','hybrid.context_length':262144,'hybrid.block_count':2,'hybrid.attention.head_count_kv':[8,1],
              'hybrid.attention.key_length':512,'hybrid.attention.value_length':512,
              'hybrid.attention.key_length_swa':256,'hybrid.attention.value_length_swa':256,
              'hybrid.attention.sliding_window':1024,'hybrid.attention.sliding_window_pattern':[True,False]}
        self.assertLess(kv_bytes(data,262144),kv_bytes(data,262144,full=True))
        self.assertGreater(kv_bytes(data,262144,padding=512),kv_bytes(data,262144))
        cfg={'mtp_backend':{'enabled':True,'draft_model':'draft.gguf'}}
        with patch('helpers.model_context.metadata',return_value=data),patch('helpers.model_context.runtime_config',return_value=cfg),patch('helpers.model_context.gpu_memory',return_value=16):
            info=context_info(dict(self.model,default=True,size=12*1024**3,options=dict(projector='',speculation='draft-mtp',draft=str(self.root/'draft.gguf'))),self.root,65536)
        self.assertGreater(info['choices'][-1]['draft_kv_gib'],0)
        self.assertLess(info['gpu_budget_gib'],info['gpu_total_gib'])
        self.assertTrue(info['choices'][-1]['may_exceed_gpu']);self.assertTrue(info['choices'][-1]['untested_long_context'])
        self.assertEqual(info['selected'],65536) # No silent change of the user's saved choice.

    def test_context_tokens_are_forwarded_to_owned_api(self):
        self.engine.catalog.set_context(self.model['id'],32768)
        with patch.object(self.engine,'training_running',return_value=False),patch('beta.engine.subprocess.Popen') as launch:
            asyncio.run(self.engine.start())
            self.assertEqual(launch.call_args.kwargs['env']['V6_API_CONTEXT_TOKENS'],'32768')
        self.engine.log.close()

    def test_authenticated_context_and_download_preferences_routes(self):
        self.engine.status=AsyncMock(return_value={'state':'offline'})
        with TestClient(create_app(self.root/'ui',self.engine)) as client:
            client.get('/');headers={'X-V6-Beta':'1'}
            url='/api/models/context';key=self.model['id']
            self.assertEqual(client.get(url,params={'model_id':key}).json()['maximum'],65536)
            self.assertEqual(client.post(url,json={'id':key,'tokens':32768}).status_code,403)
            self.assertEqual(client.post(url,headers=headers,json={'id':key,'tokens':32768}).json()['selected'],32768)
            self.assertEqual(client.post(url,headers=headers,json={'id':key,'tokens':999999}).status_code,400)
            folder=str(self.root/'downloads')
            self.assertEqual(client.post('/api/media/download-settings',headers=headers,json={'folder':folder}).json()['folder'],folder)
            self.assertEqual(client.get('/api/media/download-settings').json()['folder'],folder)
            self.assertEqual(client.post('/api/media/download-settings',headers=headers,json={'folder':'relative'}).status_code,400)


if __name__=='__main__':unittest.main()
