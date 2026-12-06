from __future__ import annotations

import uuid
from typing import Any

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams, Filter, FieldCondition, MatchValue

from functools import lru_cache
from app.config import get_settings

settings = get_settings()

@lru_cache()
def get_qdrant_client():
    if settings.qdrant_url:
        return QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key)
    return QdrantClient(path=str(settings.qdrant_path))


class VectorService:
    def __init__(self, dimension: int) -> None:
        self.dimension = dimension
        self.collection_name = "documents"
        self._client = get_qdrant_client()
        self._init_collection()

    def _init_collection(self) -> None:
        if not self._client.collection_exists(self.collection_name):
            self._client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(size=self.dimension, distance=Distance.COSINE),
            )

    def add(self, vectors: list[np.ndarray], metadata: list[dict[str, Any]]) -> list[int]:
        if not vectors:
            return []
            
        points = []
        ids = []
        for vec, meta in zip(vectors, metadata):
            # We use chunk_id as the Qdrant point ID to ensure it is an integer.
            point_id = meta.get("chunk_id")
            if point_id is None:
                point_id = uuid.uuid4().int & (1<<63)-1  # fallback to random 64-bit int
            
            ids.append(point_id)
            meta_copy = meta.copy()
            meta_copy["vector_id"] = point_id
            
            # Remove the literal vector from metadata payload to save space
            if "vector" in meta_copy:
                del meta_copy["vector"]

            points.append(
                PointStruct(
                    id=point_id,
                    vector=vec.tolist() if isinstance(vec, np.ndarray) else vec,
                    payload=meta_copy,
                )
            )
            
        self._client.upsert(
            collection_name=self.collection_name,
            points=points
        )
        return ids

    def search(self, query_vector: np.ndarray, top_k: int) -> tuple[list[int], list[float]]:
        response = self._client.query_points(
            collection_name=self.collection_name,
            query=query_vector.tolist() if isinstance(query_vector, np.ndarray) else query_vector,
            limit=top_k,
            with_payload=False
        )
        results = response.points
        indices = [res.id for res in results]
        scores = [res.score for res in results]
        return indices, scores

    def get_metadata(self, vector_ids: list[int]) -> list[dict]:
        if not vector_ids:
            return []
        points = self._client.retrieve(
            collection_name=self.collection_name,
            ids=vector_ids,
            with_payload=True
        )
        return [p.payload for p in points if p.payload]

    def delete_by_document(self, document_id: int) -> None:
        self._client.delete(
            collection_name=self.collection_name,
            points_selector=Filter(
                must=[
                    FieldCondition(
                        key="document_id",
                        match=MatchValue(value=document_id)
                    )
                ]
            )
        )

    def clear(self) -> None:
        self._client.delete_collection(collection_name=self.collection_name)
        self._init_collection()

    @property
    def total_vectors(self) -> int:
        collection_info = self._client.get_collection(self.collection_name)
        return collection_info.points_count
