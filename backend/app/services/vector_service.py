from __future__ import annotations

import uuid
from typing import Any

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams, Filter, FieldCondition, MatchValue, HasIdCondition, Range

from functools import lru_cache, wraps
from threading import RLock
from app.config import get_settings

settings = get_settings()
_vector_lock = RLock()


def serialized(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        with _vector_lock:
            return function(*args, **kwargs)
    return guarded

@lru_cache()
def _cached_qdrant_client():
    if settings.qdrant_url:
        return QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key, timeout=5)
    return QdrantClient(path=str(settings.qdrant_path), force_disable_check_same_thread=True)


@serialized
def get_qdrant_client():
    return _cached_qdrant_client()

get_qdrant_client.cache_clear = _cached_qdrant_client.cache_clear
get_qdrant_client.cache_info = _cached_qdrant_client.cache_info


class VectorService:
    def __init__(self, dimension: int) -> None:
        self.dimension = dimension
        self.collection_name = "documents"
        self._client = get_qdrant_client()
        self._init_collection()

    @serialized
    def _init_collection(self) -> None:
        if not self._client.collection_exists(self.collection_name):
            self._client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(size=self.dimension, distance=Distance.COSINE),
            )

    @serialized
    def add(self, vectors: list[np.ndarray], metadata: list[dict[str, Any]]) -> list[int]:
        if not vectors:
            return []
            
        points = []
        ids = []
        if len(vectors) != len(metadata):
            raise ValueError("Vector metadata count mismatch")
        for vec, meta in zip(vectors, metadata):
            if (type(meta.get("workspace_id")) is not int or meta["workspace_id"] < 1
                    or type(meta.get("owner_id")) is not int or meta["owner_id"] < 1):
                raise ValueError("Owned workspace metadata is required")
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

    @serialized
    def search(self, query_vector: np.ndarray, top_k: int, workspace_id: int) -> tuple[list[int], list[float]]:
        response = self._client.query_points(
            collection_name=self.collection_name,
            query=query_vector.tolist() if isinstance(query_vector, np.ndarray) else query_vector,
            limit=top_k,
            query_filter=self.workspace_filter(workspace_id),
            with_payload=False
        )
        results = response.points
        indices = [res.id for res in results]
        scores = [res.score for res in results]
        return indices, scores

    @serialized
    def get_metadata(self, vector_ids: list[int], workspace_id: int) -> list[dict]:
        if not vector_ids:
            return []
        points, _ = self._client.scroll(
            collection_name=self.collection_name,
            scroll_filter=Filter(must=[*self.workspace_filter(workspace_id).must, HasIdCondition(has_id=vector_ids)]),
            limit=len(vector_ids), with_payload=True, with_vectors=False,
        )
        return [dict(p.payload, vector_id=p.id) for p in points if p.payload]

    @serialized
    def delete_by_document(self, document_id: int, workspace_id: int) -> None:
        self._client.delete(
            collection_name=self.collection_name,
            points_selector=Filter(
                must=[
                    *self.workspace_filter(workspace_id).must,
                    FieldCondition(
                        key="document_id",
                        match=MatchValue(value=document_id)
                    )
                ]
            )
        )

    @staticmethod
    def workspace_filter(workspace_id: int) -> Filter:
        if type(workspace_id) is not int or workspace_id < 1:
            raise ValueError("Workspace is required")
        return Filter(must=[FieldCondition(key="workspace_id", match=MatchValue(value=workspace_id)),
                            FieldCondition(key="owner_id", range=Range(gt=0))])

    @serialized
    def clear(self) -> None:
        self._client.delete_collection(collection_name=self.collection_name)
        self._init_collection()

    @property
    @serialized
    def total_vectors(self) -> int:
        collection_info = self._client.get_collection(self.collection_name)
        return collection_info.points_count
