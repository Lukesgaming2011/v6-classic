"""CPU EmbeddingGemma 2 worker with isolated Transformers dependencies."""
import atexit
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]


class EmbeddingClient:
    def __init__(self, model_path):
        self.model_path = str(Path(model_path).resolve())
        self.process = None
        self.responses = None
        self.log = None
        self.lock = threading.RLock()
        self.retry_after = 0
        self.reader = None
        atexit.register(self.close)

    def close(self):
        with self.lock:
            process, self.process = self.process, None
            if process is not None:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=10)
                if self.reader is not None:
                    self.reader.join(timeout=2)
                process.stdin.close()
                process.stdout.close()
            if self.log is not None:
                self.log.close()
                self.log = None

    def start(self):
        python = ROOT / '.venv-embeddings' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        if not python.is_file():
            raise RuntimeError('Install requirements/embeddings.txt in .venv-embeddings first.')
        (ROOT / 'logs').mkdir(exist_ok=True)
        self.log = (ROOT / 'logs/embeddings.log').open('a', encoding='utf-8')
        self.responses = queue.Queue()
        self.process = subprocess.Popen(
            [str(python), '-m', 'helpers.embedding_backend', '--worker', self.model_path],
            cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
            text=True, encoding='utf-8', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        process, responses = self.process, self.responses

        def read():
            try:
                for line in process.stdout:
                    responses.put(line)
            except (OSError, ValueError):
                pass
            finally:
                responses.put(None)

        self.reader = threading.Thread(target=read, daemon=True, name='embedding-results')
        self.reader.start()

    def encode(self, texts, roles):
        with self.lock:
            if time.monotonic() < self.retry_after:
                raise RuntimeError('Embedding model recovery is pending. See logs/embeddings.log.')
            try:
                if self.process is None or self.process.poll() is not None:
                    self.close()
                    self.start()
                self.process.stdin.write(json.dumps({'texts': texts, 'roles': roles}) + '\n')
                self.process.stdin.flush()
                line = self.responses.get(timeout=120)
                if line is None:
                    raise RuntimeError('The embedding worker exited. See logs/embeddings.log.')
                result = json.loads(line)
                if 'error' in result:
                    raise RuntimeError(result['error'])
                vectors = result['vectors']
                if len(vectors) != len(texts) or any(len(vector) != 768 for vector in vectors):
                    raise RuntimeError('The embedding worker returned incompatible vectors.')
                return vectors
            except Exception:
                self.close()
                self.retry_after = time.monotonic() + 60
                raise


def run_worker(model_path):
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TOKENIZERS_PARALLELISM'] = 'false'
    with redirect_stdout(sys.stderr):
        import torch
        from transformers import AutoConfig, AutoModel, AutoTokenizer
        torch.set_num_threads(min(4, os.cpu_count() or 1))
        config = AutoConfig.from_pretrained(model_path, local_files_only=True)
        config.vision_config = None
        config.audio_config = None
        model = AutoModel.from_pretrained(
            model_path, config=config, dtype=torch.float32, local_files_only=True,
            trust_remote_code=False).to('cpu').eval()
        tokenizer = AutoTokenizer.from_pretrained(model_path, local_files_only=True)
    for line in sys.stdin:
        try:
            request = json.loads(line)
            texts, roles = request['texts'], request['roles']
            if len(texts) != len(roles) or any(role not in ('query', 'document') for role in roles):
                raise ValueError('Choose query or document embeddings for each text.')
            vectors = []
            with redirect_stdout(sys.stderr), torch.inference_mode():
                for start in range(0, len(texts), 8):
                    formatted = [
                        ('task: search result | query: ' if role == 'query' else 'title: none | text: ') + text
                        for text, role in zip(texts[start:start+8], roles[start:start+8])]
                    inputs = tokenizer(formatted, padding=True, truncation=True, max_length=2048, return_tensors='pt')
                    hidden = model(**inputs).last_hidden_state
                    mask = inputs['attention_mask'].unsqueeze(-1).to(hidden.dtype)
                    pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1)
                    vectors.extend(torch.nn.functional.normalize(pooled.float(), p=2, dim=-1).tolist())
            result = {'vectors': vectors}
        except Exception as exc:
            result = {'error': str(exc)[:500]}
        print(json.dumps(result), flush=True)


if __name__ == '__main__':
    run_worker(sys.argv[2])
