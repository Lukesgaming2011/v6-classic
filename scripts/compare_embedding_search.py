"""Paired local retrieval and answer evaluation on synthetic, frozen memories."""
import json
from pathlib import Path
import random
import re
import socket
import statistics
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers import vector_memory, memory_helpers
from helpers.mtp_backend import ManagedServer, HttpTransport
from beta.models import ModelCatalog

# Each row contains a memory, its answer, a direct question and a paraphrase.
FACTS = [
    ("My preferred interface accent is indigo.", "indigo", "What accent color do I prefer?", "Which hue should you use to highlight my app?"),
    ("My backup server hostname is cedar-vault.", "cedar-vault", "What is my backup server hostname?", "Which machine holds my safety copies?"),
    ("I prefer new programs written in Python.", "Python", "What programming language do I prefer?", "Which language should you use when building a utility for me?"),
    ("My artwork export folder is R:/Artwork/Exports.", "R:/Artwork/Exports", "Where do I export artwork?", "What directory should receive the pictures I finish?"),
    ("The bedroom lights use Philips Hue.", "Philips Hue", "What controls the bedroom lights?", "Which platform runs the lamps where I sleep?"),
    ("The kitchen lights use Hubspace.", "Hubspace", "What controls the kitchen lights?", "Which platform runs the lamps where I cook?"),
    ("My code editor is VSCodium.", "VSCodium", "Which code editor do I use?", "What application should open when I want to edit source code?"),
    ("My favorite music genre is bossa nova.", "bossa nova", "What is my favorite music genre?", "What style of songs should you pick for me?"),
    ("Quiet hours begin at 22:30.", "22:30", "When do quiet hours begin?", "At what time should noisy notifications stop for the night?"),
    ("The photo backup drive has 6 TB of capacity.", "6 TB", "How large is my photo backup drive?", "How much can the disk for my picture safety copies hold?"),
    ("The movie library drive has 14 TB of capacity.", "14 TB", "How large is my movie library drive?", "How much can the disk containing my film collection hold?"),
    ("Project Atlas must be delivered as a 4K MP4.", "4K MP4", "What delivery format does Project Atlas need?", "How should I export the final Atlas project?"),
    ("Project Ember must be delivered as a PDF.", "PDF", "What delivery format does Project Ember need?", "How should I export the final Ember project?"),
    ("My preferred paper size for printing is A4.", "A4", "What paper size do I prefer?", "Which sheet format should a printable document use?"),
    ("I commute using a folding bicycle.", "folding bicycle", "How do I commute?", "What do I normally ride to get to work?"),
    ("I manage my calendar in Thunderbird.", "Thunderbird", "Which app contains my calendar?", "Where do I keep track of appointments?"),
    ("Downloaded files go in R:/Incoming.", "R:/Incoming", "Where do downloaded files go?", "Which directory receives files I fetch from the internet?"),
    ("I take screenshots using ShareX.", "ShareX", "What screenshot application do I use?", "Which utility should capture a still of my desktop?"),
    ("My preferred application theme is charcoal.", "charcoal", "What application theme do I prefer?", "Which background style should my app use?"),
    ("I prefer the Atkinson Hyperlegible font for long documents.", "Atkinson Hyperlegible", "Which font do I prefer for documents?", "Which typeface should you use for an article I will read?"),
    ("I manage Python packages with uv.", "uv", "How do I manage Python packages?", "Which dependency manager should install libraries for my scripts?"),
    ("Tessa coordinates Project Atlas.", "Tessa", "Who coordinates Project Atlas?", "Who should receive a status update about Atlas?"),
    ("Project Cedar is due on April 12.", "April 12", "When is Project Cedar due?", "By which date must Cedar be finished?"),
    ("I prefer distances displayed in kilometers.", "kilometers", "What distance unit do I prefer?", "Which units should you use to show the length of a trip?"),
]
UNKNOWN = [
    "What brand is my desk chair?", "What is my cat's name?", "What is my preferred breakfast?",
    "Which city was I born in?", "What size shoes do I wear?", "What is my car registration?",
    "What is the office Wi-Fi password?", "Which hotel did I book last summer?",
]


def percentile(values, quantile):
    return sorted(values)[round((len(values)-1)*quantile)] if values else None


def main():
    output = ROOT / 'logs/embedding-comparison'
    output.mkdir(parents=True, exist_ok=True)
    report = {'scope': 'Synthetic personal-memory search and controlled Gemma replies; no tools or live personal memories.',
              'generation_context': 8192, 'temperature': 0, 'seed': 42, 'retrieval': [], 'answers': []}
    def save():
        temporary = output / 'report.tmp'
        temporary.write_text(json.dumps(report, indent=2), encoding='utf-8')
        temporary.replace(output / 'report.json')

    memories = [fact[0] for fact in FACTS]
    random.Random(31118).shuffle(memories)
    cases = [{'id':f'{index}-{style}', 'query':fact[style+2], 'expected':fact[1],
              'memory':fact[0], 'style':'direct' if style == 0 else 'paraphrase'}
             for index, fact in enumerate(FACTS) for style in range(2)]
    cases.extend({'id':f'unknown-{index}', 'query':query, 'expected':None, 'memory':None, 'style':'unknown'}
                 for index, query in enumerate(UNKNOWN))
    indices, server = {}, None
    with tempfile.TemporaryDirectory() as folder:
        try:
            for name in ('old', 'embeddinggemma2'):
                with patch.object(vector_memory, 'INDEX_FILE', str(Path(folder)/f'{name}.json')):
                    index = vector_memory.VectorMemoryIndex()
                indices[name] = index
                if name == 'old':
                    index._neural_tried = True
                start = time.perf_counter()
                with patch.object(vector_memory, 'INDEX_FILE', str(Path(folder)/f'{name}.json')):
                    index.get_embeddings(memories, ['document']*len(memories))
                report.setdefault('index_seconds', {})[name] = time.perf_counter()-start
                if name != 'old' and not any(key.startswith('embeddinggemma2-v1:') for key in index.cache):
                    raise RuntimeError('Neural embeddings failed. Refusing to measure a fallback as EmbeddingGemma 2.')
            for position, case in enumerate(cases):
                row = dict(case, results={})
                for name in (('old','embeddinggemma2') if position%2 == 0 else ('embeddinggemma2','old')):
                    with patch.object(vector_memory, 'INDEX_FILE', str(Path(folder)/f'{name}.json')):
                        start = time.perf_counter()
                        ranked = indices[name].rank_items(case['query'], memories, top_k=3, legacy=True)
                        elapsed = time.perf_counter()-start
                    row['results'][name] = dict(top=ranked, seconds=elapsed,
                        top1=bool(case['memory'] and ranked and ranked[0] == case['memory']),
                        top3=bool(case['memory'] and case['memory'] in ranked),
                        abstained=not ranked)
                report['retrieval'].append(row)
            report['retrieval_summary'] = {}
            for name in indices:
                rows = [row['results'][name] for row in report['retrieval']]
                positives = [row['results'][name] for row in report['retrieval'] if row['expected'] is not None]
                negatives = [row['results'][name] for row in report['retrieval'] if row['expected'] is None]
                report['retrieval_summary'][name] = dict(
                    top1=sum(row['top1'] for row in positives), top3=sum(row['top3'] for row in positives),
                    positive_cases=len(positives), no_memory_abstentions=sum(row['abstained'] for row in negatives),
                    no_memory_cases=len(negatives), median_seconds=statistics.median(row['seconds'] for row in rows),
                    p95_seconds=percentile([row['seconds'] for row in rows], .95))
            save()
            print('RETRIEVAL', json.dumps(report['retrieval_summary']), flush=True)

            # Use the user's selected 12B model with identical inference settings in both arms.
            catalog = ModelCatalog(ROOT, ROOT/'data/beta/models.json')
            model = catalog.current()
            if '12B' not in model['name']:
                model = next(item for item in catalog.items() if item['default'])
            config = json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
            with socket.socket() as probe:
                probe.bind(('127.0.0.1',0))
                port = probe.getsockname()[1]
            settings = dict(config.get('mtp_backend', {}), port=port, generic=True, spec_type='none',
                            reasoning='off', startup_timeout=180)
            performance = config.get('performance', {})
            hardware = dict(n_ctx=8192, n_gpu_layers=-1, n_batch=performance.get('n_batch',2048),
                            n_ubatch=performance.get('n_ubatch',512), n_threads=6,
                            flash_attn=True, swa_full=False)
            server = ManagedServer(ROOT, settings, model['path'], '', hardware)
            report['chat_model'] = model['name']
            save()
            print('Loading controlled chat model', model['name'].encode('ascii','replace').decode(), flush=True)
            server.start()
            transport = HttpTransport(server.url, timeout=120)
            transport.json('/v1/chat/completions', {'messages':[{'role':'user','content':'Reply ready.'}],
                                                  'temperature':0,'seed':42,'max_tokens':16})
            answer_cases = report['retrieval']
            retrieve = memory_helpers.retrieve_memories
            for position, case in enumerate(answer_cases):
                row = {key:case[key] for key in ('id','query','expected')}
                row['results'] = {}
                for name in (('old','embeddinggemma2') if position%2 == 0 else ('embeddinggemma2','old')):
                    # Build the same memory context used by normal chat, with synthetic storage.
                    with patch.object(vector_memory,'INDEX_FILE',str(Path(folder)/f'{name}.json')), \
                         patch.object(vector_memory,'vector_index',indices[name]), \
                         patch.object(memory_helpers,'load_memory',return_value={'preferences':memories}), \
                         patch.object(memory_helpers,'retrieve_memories',side_effect=lambda query: retrieve(query, for_context=False)), \
                         patch.object(memory_helpers,'query_knowledge_graph',return_value=''):
                        memory = memory_helpers.format_memory_context(case['query'])
                    messages = [
                        {'role':'system','content':'Answer the user using only the supplied saved memories. Reply in one short sentence. If the requested fact is absent, reply UNKNOWN. Do not infer missing personal details.'},
                        {'role':'system','content':memory or 'No relevant saved memories.'},
                        {'role':'user','content':case['query']}]
                    start = time.perf_counter()
                    result = transport.json('/v1/chat/completions',dict(messages=messages,temperature=0,seed=42,max_tokens=96))
                    elapsed = time.perf_counter()-start
                    reply = result['choices'][0]['message']['content'] or ''
                    expected = case['expected']
                    correct = (re.search(r'(?<!\w)'+re.escape(expected)+r'(?!\w)',reply,re.I) is not None
                               if expected else reply.strip().strip('.').casefold() == 'unknown')
                    row['results'][name] = dict(reply=reply, correct=correct, seconds=elapsed,
                                                memory_context=memory, finish_reason=result['choices'][0].get('finish_reason'))
                report['answers'].append(row)
                save()
                print('ANSWER', len(report['answers']), '/'+str(len(answer_cases)), case['id'],
                      {name:row['results'][name]['correct'] for name in indices}, flush=True)
            report['answer_summary'] = {}
            for name in indices:
                rows = [row['results'][name] for row in report['answers']]
                report['answer_summary'][name] = dict(correct=sum(row['correct'] for row in rows),
                    total=len(rows), median_seconds=statistics.median(row['seconds'] for row in rows),
                    p95_seconds=percentile([row['seconds'] for row in rows], .95))
            report['paired_answer_changes'] = dict(
                improved=sum(not row['results']['old']['correct'] and row['results']['embeddinggemma2']['correct'] for row in report['answers']),
                regressed=sum(row['results']['old']['correct'] and not row['results']['embeddinggemma2']['correct'] for row in report['answers']))
            report['complete'] = True
            save()
            print('SUMMARY',json.dumps(report['answer_summary']),flush=True)
        except Exception as exc:
            report['error'] = str(exc)
            save()
            raise
        finally:
            if server is not None:
                server.stop()
            for index in indices.values():
                if index._neural_embedder is not None:
                    index._neural_embedder.close()


if __name__ == '__main__':
    main()
