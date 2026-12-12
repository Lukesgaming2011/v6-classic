from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from beta.store import SessionStore,Store
from helpers import inference_guard as guard


class TemporaryChatTests(unittest.TestCase):
    def test_saving_temporary_chat_keeps_messages_and_attachment_files(self):
        with tempfile.TemporaryDirectory() as root:
            store=SessionStore(root)
            key=store.create(True)['id']
            original=store.temporary.uploads/'image.png'
            original.write_bytes(b'generated image')
            original.with_suffix('.png.parts.json').write_text('[]',encoding='utf-8')
            image=store.attach(key,'Generated image.png','image','image/png',original,original.stat().st_size,'')
            message=store.add(key,'assistant','',[image['id']])
            self.assertEqual(store.chats(),[])
            self.assertFalse(store.promote(key)['temporary'])
            self.assertEqual(store.promote(key)['id'],key)
            store.close()

            reopened=Store(root)
            self.assertEqual(reopened.messages(key)[0]['id'],message)
            attachment=reopened.attachment(image['id'],key,private=True)
            target=Path(attachment['path'])
            self.assertEqual(target.read_bytes(),b'generated image')
            self.assertEqual(target.with_suffix('.png.parts.json').read_text(encoding='utf-8'),'[]')
            self.assertEqual(reopened.generated_images()[0]['chat_id'],key)

    def test_temporary_storage_is_destroyed_but_saved_chat_survives(self):
        with tempfile.TemporaryDirectory() as root:
            store=SessionStore(root);saved=store.create();temporary=store.create(True)
            store.add(saved['id'],'user','keep this')
            store.add(temporary['id'],'user','do not retain this')
            scratch=store.temporary.root;(scratch/'attachments'/'sample.txt').write_text('temporary')
            store.close();self.assertFalse(scratch.exists())
            reopened=Store(root)
            self.assertEqual(reopened.messages(saved['id'])[0]['text'],'keep this')
            with self.assertRaises(KeyError):reopened.chat(temporary['id'])

    def test_temporary_context_neither_retrieves_nor_archives_and_resets_afterward(self):
        class Model:
            def n_ctx(self):return 4096
            def create_chat_completion(self,**kwargs):return {'choices':[]}
        model=guard.install_context_guard(Model())
        messages=[{'role':'user','content':'ephemeral prompt'}]
        with patch.object(guard.context_manager,'get_safe_context_token_budget',return_value=2048), \
             patch.object(guard.context_manager,'count_prompt_tokens',return_value=10), \
             patch.object(guard.context_manager,'prune_messages',return_value=(messages,[])) as prune, \
             patch.object(guard.context_matrix,'fit_context',return_value=(messages,[],{})) as archive, \
             patch.object(guard.experience_memory,'enrich',return_value=(messages,0)) as memory, \
             patch.object(guard.project_evidence,'enrich',return_value=(messages,0)) as evidence:
            with guard.ephemeral_inference():model._v6_prepare_messages(list(messages))
            prune.assert_called_once();archive.assert_not_called();memory.assert_not_called();evidence.assert_not_called()
            self.assertTrue(model._v6_last_context_stats['temporary'])
            model._v6_prepare_messages(list(messages))
            archive.assert_called_once();memory.assert_called_once();evidence.assert_called_once()


if __name__=='__main__':unittest.main()
