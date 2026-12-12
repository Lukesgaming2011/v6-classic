from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from helpers import vector_memory
from helpers.embedding_backend import EmbeddingClient


class EmbeddingMemoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.index_file = Path(self.folder.name) / 'index.json'
        self.config_file = Path(self.folder.name) / 'config.json'
        self.config_file.write_text('{}')
        for target, value in [('INDEX_FILE', str(self.index_file)), ('CONFIG_FILE', str(self.config_file))]:
            replacement = patch.object(vector_memory, target, value)
            replacement.start()
            self.addCleanup(replacement.stop)

    def index(self):
        index = vector_memory.VectorMemoryIndex()
        index._neural_tried = True
        index._neural_embedder = EmbeddingClient(Path(self.folder.name) / 'model')
        return index

    def test_query_and_document_prompts_have_separate_caches(self):
        index = self.index()
        legacy_key = hashlib.md5(b'same text').hexdigest()
        index.cache[legacy_key] = [0.0] * 384
        query, document = [1.0, 0.0] + [0.0]*766, [0.0, 1.0] + [0.0]*766
        with patch.object(index._neural_embedder, 'encode', return_value=[query, document]) as encode:
            result = index.get_embeddings(['same text', 'same text'], ['query', 'document'])
            self.assertEqual(result, [query, document])
            self.assertEqual(index.get_embedding('same text'), document)
            encode.assert_called_once_with(['same text', 'same text'], ['query', 'document'])
        saved = json.loads(self.index_file.read_text())
        self.assertEqual(len(saved), 3)

    def test_failure_uses_matching_fallback_vectors_for_entire_batch(self):
        index = self.index()
        with patch.object(index._neural_embedder, 'encode', return_value=[[1.0]+[0.0]*767]):
            self.assertEqual(len(index.get_embedding('cached document')), 768)
        with patch.object(index._neural_embedder, 'encode', side_effect=RuntimeError('fixture failure')):
            result = index.get_embeddings(['fresh query', 'cached document'], ['query', 'document'])
        self.assertEqual(result, [vector_memory.get_text_embedding('fresh query'),
                                  vector_memory.get_text_embedding('cached document')])
        self.assertEqual(vector_memory.cosine_similarity([1.0]*384, [1.0]*768), 0.0)

    def test_rank_items_uses_query_role_and_document_role_for_normal_memory_items(self):
        index = self.index()
        relevant = 'I avoid meals made with meat.'
        unrelated = 'I enjoy ambient music.'
        vectors = [[1.0]+[0.0]*767, [0.0,1.0]+[0.0]*766, [1.0]+[0.0]*767]
        with patch.object(index._neural_embedder, 'encode', return_value=vectors) as encode:
            ranked = index.rank_items('Dinner suggestions?', [unrelated, relevant], top_k=2)
        self.assertEqual(ranked[0], relevant)
        self.assertEqual(encode.call_args.args[1], ['query', 'document', 'document'])

    def test_hash_search_still_accepts_empty_memory_items(self):
        index = vector_memory.VectorMemoryIndex()
        index._neural_tried = True
        self.assertEqual(index.get_embedding(''), [0.0]*384)

    def test_gate_rejects_generic_overlap_and_preserves_semantic_paraphrase(self):
        index = self.index()
        noisy = 'My preferred tea is genmaicha.'
        relevant = 'I use loose green leaves for my evening drink.'
        vectors = [[1.0, 0.0], [0.71, (1 - 0.71**2)**0.5], [0.81, (1 - 0.81**2)**0.5]]
        with patch.object(index._neural_embedder, 'encode', return_value=vectors):
            query = 'What is my preferred tea?'
            self.assertIn(noisy, index.rank_items(query, [noisy, relevant], legacy=True))
            self.assertEqual(index.rank_items(query, [noisy, relevant]), [relevant])

    def test_unrelated_prompt_does_not_receive_identity_fallback(self):
        from helpers import memory_helpers
        index = vector_memory.VectorMemoryIndex()
        index._neural_tried = True
        with patch.object(vector_memory, 'vector_index', index), \
             patch.object(memory_helpers, '_LOCK', nullcontext()), \
             patch.object(memory_helpers, 'load_memory', return_value={'user_facts': ['My name is Alex.']}), \
             patch.object(memory_helpers, 'query_knowledge_graph', return_value=''):
            self.assertEqual(memory_helpers.format_memory_context('How do I prune a rose bush?'), '')
            self.assertIn('Alex', memory_helpers.format_memory_context('What is my name?'))


if __name__ == '__main__':
    unittest.main()
