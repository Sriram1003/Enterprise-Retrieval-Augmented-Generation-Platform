from __future__ import annotations

import logging
import os

import numpy as np

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


class EmbeddingService:
    def __init__(self, model_name: str = "text-embedding-3-small") -> None:
        self._provider = settings.llm_provider
        self._model_name = model_name if self._provider == "openai" else "BAAI/bge-small-en-v1.5"
        self._dimension: int | None = None
        self._st_model: object | None = None
        logger.info(f"EmbeddingService initialized with provider={self._provider}, model={self._model_name}")

    def _openai_embed(self, texts: list[str]) -> list[np.ndarray]:
        import openai
        client = openai.OpenAI(api_key=settings.openai_api_key)
        
        if not texts:
            return []
            
        try:
            response = client.embeddings.create(
                input=texts,
                model=self._model_name
            )
        except openai.RateLimitError as e:
            raise RuntimeError("OpenAI API quota exceeded for Embeddings. Please check billing details.") from e
        embeddings = [np.array(res.embedding, dtype=np.float32) for res in response.data]
        if embeddings:
            self._dimension = embeddings[0].shape[0]
        return embeddings

    def _st_embed(self, texts: list[str]) -> list[np.ndarray]:
        if self._st_model is None:
            from sentence_transformers import SentenceTransformer
            self._st_model = SentenceTransformer(self._model_name)
        
        embeddings = self._st_model.encode(
            texts, show_progress_bar=False, normalize_embeddings=True
        )
        self._dimension = embeddings.shape[1]
        return [embeddings[i] for i in range(embeddings.shape[0])]

    def embed(self, texts: list[str]) -> list[np.ndarray]:
        if not texts:
            return []
        
        if self._provider == "openai":
            return self._openai_embed(texts)
        else:
            return self._st_embed(texts)

    @property
    def dimension(self) -> int:
        if self._dimension is None:
            self._dimension = 1536 if self._provider == "openai" else 384
        return self._dimension
