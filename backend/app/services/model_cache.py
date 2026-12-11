from threading import RLock

_lock = RLock()
_embeddings = {}
_rerankers = {}


def embedding_model(name):
    with _lock:
        if name not in _embeddings:
            from sentence_transformers import SentenceTransformer
            _embeddings[name] = SentenceTransformer(name)
        return _embeddings[name]


def rerank(pairs):
    with _lock:
        name = 'cross-encoder/ms-marco-MiniLM-L-6-v2'
        if name not in _rerankers:
            from sentence_transformers import CrossEncoder
            _rerankers[name] = CrossEncoder(name)
        return _rerankers[name].predict(pairs)


def encode(name, texts):
    with _lock:
        return embedding_model(name).encode(texts, show_progress_bar=False, normalize_embeddings=True)
