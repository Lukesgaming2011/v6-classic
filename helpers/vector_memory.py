import os
import sys
import json
import re
import math
import hashlib
import threading
import logging

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
INDEX_FILE = os.path.join(script_dir, "vector_index.json")
CONFIG_FILE = os.path.join(project_dir, "config.json")

_VECTOR_LOCK = threading.RLock()
VECTOR_DIM = 384
EMBEDDINGGEMMA_MIN_COSINE = 0.75
GENERIC_MEMORY_TERMS = {
    "my", "me", "is", "it", "do", "of", "in", "to", "on", "at", "by", "which",
    "name", "use", "using", "prefer", "preferred", "favorite", "like", "usually",
}

# Pre-computed character trigram hash weights for zero-dependency semantic vector embeddings
def _hash_trigram(tri):
    h = 0
    for char in tri:
        h = (h * 31 + ord(char)) & 0xFFFFFFFF
    return h % VECTOR_DIM

# --- Semantic Concept & Synonym Map for High-Fidelity Query Expansion ---
SEMANTIC_SYNONYM_GROUPS = [
    {"code", "coding", "program", "programming", "python", "script", "scripting", "bug", "error", "traceback", "syntax", "compile", "py_compile", "patch"},
    {"music", "song", "track", "audio", "subsonic", "supersonic", "spotify", "playlist", "album", "artist", "sound", "stream"},
    {"movie", "video", "film", "disc", "dvd", "bluray", "rip", "transcode", "handbrake", "mkv", "mp4", "cinema"},
    {"nas", "storage", "transfer", "network", "server", "share", "backup", "disk", "drive", "remote"},
    {"pc", "desktop", "window", "windows", "app", "application", "task", "process", "volume", "screen", "monitor", "automation"},
    {"prefer", "preference", "like", "likes", "love", "dislike", "favorite", "favourite", "taste"},
    {"interest", "hobby", "hobbies", "passion", "curious", "enthusiast"},
    {"learn", "learning", "remember", "fact", "note", "memory", "solution", "fix", "lesson", "knowledge"},
    {"weather", "temperature", "forecast", "rain", "sunny", "climate"},
    {"photo", "image", "picture", "screenshot", "camera", "visual", "art", "render"}
]

def _expand_semantic_terms(query_words: set) -> dict:
    """
    Expands query words with conceptual synonyms.
    Returns a dict of {word: weight} where direct query words have weight 1.0
    and conceptually related synonyms have weight 0.5.
    """
    weights = {w: 1.0 for w in query_words}
    for word in list(query_words):
        for group in SEMANTIC_SYNONYM_GROUPS:
            if word in group:
                for syn in group:
                    if syn not in weights:
                        weights[syn] = 0.55
    return weights

def get_text_embedding(text):
    """
    Computes a 384-dimensional normalized dense semantic vector representation for input text.
    Combines subword trigrams, word hashing with length weighting, and word bigrams.
    """
    if not text or not str(text).strip():
        return [0.0] * VECTOR_DIM

    text_clean = re.sub(r'[^a-zA-Z0-9\s]', ' ', str(text).lower()).strip()
    words = text_clean.split()
    if not words:
        return [0.0] * VECTOR_DIM

    vec = [0.0] * VECTOR_DIM

    # Word-level features & character trigrams
    for i, w in enumerate(words):
        # Word hash feature weighted by log length
        w_weight = 1.0 + math.log(max(len(w), 1))
        w_hash = (int(hashlib.md5(w.encode("utf-8")).hexdigest(), 16)) % VECTOR_DIM
        vec[w_hash] += 2.0 * w_weight

        # Subword trigrams for morphological/root matching
        padded = f"#{w}#"
        for j in range(len(padded) - 2):
            tri = padded[j:j+3]
            idx = _hash_trigram(tri)
            vec[idx] += 0.6

        # Bigram feature to capture consecutive word context
        if i < len(words) - 1:
            bigram = f"{w}_{words[i+1]}"
            b_hash = (int(hashlib.md5(bigram.encode("utf-8")).hexdigest(), 16)) % VECTOR_DIM
            vec[b_hash] += 1.2

    # L2 Normalization
    magnitude = math.sqrt(sum(v * v for v in vec))
    if magnitude > 0:
        vec = [v / magnitude for v in vec]

    return vec

def cosine_similarity(vec1, vec2):
    """Calculates cosine similarity between two normalized vectors."""
    if not vec1 or not vec2 or len(vec1) != len(vec2):
        return 0.0
    dot_product = sum(a * b for a, b in zip(vec1, vec2))
    return max(0.0, min(1.0, dot_product))

def _calculate_lexical_score(text: str, weighted_query_terms: dict, query_clean: str) -> float:
    """
    Computes BM25-inspired lexical matching with term weighting and exact phrase bonuses.
    """
    if not text or not weighted_query_terms:
        return 0.0

    text_lower = str(text).lower()
    text_words = set(re.findall(r'\b[a-z0-9_]{2,}\b', text_lower))
    if not text_words:
        return 0.0

    matched_weight = 0.0
    total_query_weight = sum(weighted_query_terms.values()) or 1.0

    for term, weight in weighted_query_terms.items():
        if term in text_words:
            matched_weight += weight

    lex_score = matched_weight / max(1.0, math.sqrt(total_query_weight * len(text_words)))

    # Exact query substring bonus (boosts exact matches)
    if query_clean and len(query_clean) >= 3 and query_clean in text_lower:
        lex_score += 0.35

    return min(1.0, lex_score)

class VectorMemoryIndex:
    def __init__(self):
        self.cache = {}
        self._neural_embedder = None
        self._neural_tried = False
        self.load_index()

    def _init_neural_embedder_if_available(self):
        """Attempts to load a local GGUF embedding model if configured or discovered."""
        if self._neural_tried:
            return self._neural_embedder
        self._neural_tried = True

        embed_model_path = None
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8-sig") as cf:
                    cfg = json.load(cf)
                    embed_model_path = cfg.get("system", {}).get("embedding_model_path")
            except Exception:
                pass

        if not embed_model_path:
            # Check for any gguf embedding model in project directory
            candidates = [
                os.path.join(project_dir, "bge-small-en-v1.5-q8_0.gguf"),
                os.path.join(project_dir, "all-MiniLM-L6-v2-Q4_K_M.gguf")
            ]
            for c in candidates:
                if os.path.exists(c):
                    embed_model_path = c
                    break

        if embed_model_path and os.path.exists(embed_model_path):
            try:
                if os.path.isdir(embed_model_path):
                    from helpers.embedding_backend import EmbeddingClient
                    self._neural_embedder = EmbeddingClient(embed_model_path)
                    return self._neural_embedder
                from llama_cpp import Llama
                self._neural_embedder = Llama(
                    model_path=embed_model_path,
                    embedding=True,
                    n_threads=max(1, os.cpu_count() // 2),
                    verbose=False
                )
            except Exception:
                self._neural_embedder = None

        return self._neural_embedder

    def load_index(self):
        with _VECTOR_LOCK:
            if os.path.exists(INDEX_FILE):
                try:
                    with open(INDEX_FILE, "r", encoding="utf-8") as f:
                        self.cache = json.load(f)
                except Exception:
                    self.cache = {}

    def save_index(self):
        with _VECTOR_LOCK:
            try:
                temporary = INDEX_FILE + f'.{os.getpid()}.{threading.get_ident()}.tmp'
                with open(temporary, "w", encoding="utf-8") as f:
                    json.dump(self.cache, f)
                os.replace(temporary, INDEX_FILE)
            except Exception:
                pass

    def get_embedding(self, text, role="document"):
        return self.get_embeddings([text], [role])[0]

    def get_embeddings(self, texts, roles):
        return self._embedding_batch(texts, roles)[0]

    def _embedding_batch(self, texts, roles):
        from helpers.embedding_backend import EmbeddingClient
        texts = [str(text).strip() for text in texts]
        if len(texts) != len(roles) or any(role not in ("query", "document") for role in roles):
            raise ValueError("Choose a query or document role for each embedding.")
        with _VECTOR_LOCK:
            embedder = self._init_neural_embedder_if_available()
            if isinstance(embedder, EmbeddingClient):
                config_path = os.path.join(embedder.model_path, "config.json")
                stamp = os.stat(config_path).st_mtime_ns if os.path.isfile(config_path) else 0
                weights_path = os.path.join(embedder.model_path, "model.safetensors")
                weights_stamp = os.stat(weights_path).st_mtime_ns if os.path.isfile(weights_path) else 0
                space = f"embeddinggemma2-v1:{embedder.model_path}:{stamp}:{weights_stamp}"
            elif embedder is not None:
                space = "gguf-v1:" + str(getattr(embedder, "model_path", "local"))
            else:
                space = "hash-v1"
            keys = [space + ":" + role + ":" + hashlib.sha256(text.encode("utf-8")).hexdigest()
                    for text, role in zip(texts, roles)]
            missing = [index for index, key in enumerate(keys) if key not in self.cache]
            if missing:
                try:
                    if isinstance(embedder, EmbeddingClient):
                        vectors = embedder.encode([texts[index] for index in missing], [roles[index] for index in missing])
                    elif embedder is not None:
                        vectors = [embedder.create_embedding(texts[index])["data"][0]["embedding"] for index in missing]
                    else:
                        vectors = [get_text_embedding(texts[index]) for index in missing]
                    for index, vector in zip(missing, vectors):
                        magnitude = math.sqrt(sum(value * value for value in vector))
                        if not math.isfinite(magnitude) or (embedder is not None and not magnitude):
                            raise ValueError("The embedding model returned an invalid vector.")
                        self.cache[keys[index]] = [value / magnitude for value in vector] if magnitude else vector
                    self.save_index()
                except Exception as exc:
                    logging.getLogger(__name__).warning("Neural memory search unavailable: %s", exc)
                    # Recompute the entire ranking batch in one space after a failure.
                    return [get_text_embedding(text) for text in texts], "hash-v1"
            return [self.cache[key] for key in keys], space

    def score_items(self, query, items, text_key=None):
        """
        Ranks a list of memory items against a query using Enhanced Hybrid RAG Scoring:
        60% Semantic Vector Cosine Similarity + 40% Weighted Concept & Lexical Matching.
        """
        if not items:
            return []

        query_clean = str(query).strip().lower()
        
        raw_words = set(re.findall(r'\b[a-z0-9_]{2,}\b', query_clean))
        stopwords = {
            "the", "and", "for", "with", "this", "that", "from", "your", 
            "will", "have", "what", "how", "you", "about", "are", "was",
            "were", "been", "does", "did", "can", "could", "tell"
        }
        filtered_query_words = raw_words - stopwords
        if not filtered_query_words:
            filtered_query_words = raw_words

        # Expand with conceptual synonyms
        weighted_terms = _expand_semantic_terms(filtered_query_words)

        texts = []
        for item in items:
            if text_key and isinstance(item, dict):
                text_to_score = str(item.get(text_key, ""))
                if "topics" in item and isinstance(item["topics"], list):
                    text_to_score += " " + " ".join(item["topics"])
            elif isinstance(item, dict):
                text_to_score = " ".join([str(v) for v in item.values()])
            else:
                text_to_score = str(item)

            texts.append(text_to_score)
        vectors, space = self._embedding_batch([query_clean, *texts], ["query", *(["document"] * len(texts))])
        query_vec = vectors[0]
        scored_items = []
        specific_words = filtered_query_words - GENERIC_MEMORY_TERMS
        for item, text_to_score, item_vec in zip(items, texts, vectors[1:]):
            sem_score = cosine_similarity(query_vec, item_vec)
            lex_score = _calculate_lexical_score(text_to_score, weighted_terms, query_clean)

            # Enhanced Hybrid RAG score
            hybrid_score = (0.60 * sem_score) + (0.40 * lex_score)
            if space.startswith("embeddinggemma2-v1:"):
                relevant = sem_score >= EMBEDDINGGEMMA_MIN_COSINE
            else:
                document_words = set(re.findall(r'\b[a-z0-9_]{2,}\b', text_to_score.lower()))
                relevant = bool(specific_words & document_words) and hybrid_score >= 0.17
            scored_items.append((hybrid_score, relevant, item))

        scored_items.sort(key=lambda x: x[0], reverse=True)
        return scored_items

    def rank_items(self, query, items, text_key=None, top_k=5, *, legacy=False):
        scored = self.score_items(query, items, text_key)
        return [item for hybrid, relevant, item in scored
                if (hybrid > 0.04 if legacy else relevant)][:top_k]

vector_index = VectorMemoryIndex()
