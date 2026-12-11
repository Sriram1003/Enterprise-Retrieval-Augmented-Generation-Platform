import os
import sys
import time
import argparse
from app.auth import WorkspaceAccess

# Ensure imports work from backend directory
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app.database import SessionLocal
from app.services.embedding_service import EmbeddingService
from app.services.vector_service import VectorService
from app.services.search_service import SearchService
from app.services.rag_service import RAGService

def run_test(user_id: int, workspace_id: int):
    print("Initializing services...")
    db = SessionLocal()
    embedding = EmbeddingService()
    vector = VectorService(dimension=384)
    search_service = SearchService(embedding, vector)
    rag = RAGService()
    
    query = "What is the purpose of HTML and CSS?"
    print(f"\nQuery: {query}")
    
    chunks, citations, latency = search_service.search(query, top_k=5, db=db, access=WorkspaceAccess(user_id, workspace_id))
    print(f"Retrieved {len(chunks)} chunks in {latency:.2f}ms\n")
    
    for c in chunks:
        print(f"- [RRF/Cross-Encoder Score: {c.similarity_score:.4f}] {c.document_name} Page {c.chunk_position}")
        
    print("\nCalling LLM...")
    answer, sources = rag.generate(query, chunks)
    print(f"\nLLM Response:\n{answer}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Operator-only local diagnostic; may invoke the configured LLM")
    parser.add_argument("--user-id", required=True, type=int)
    parser.add_argument("--workspace-id", required=True, type=int)
    args = parser.parse_args()
    run_test(args.user_id, args.workspace_id)
