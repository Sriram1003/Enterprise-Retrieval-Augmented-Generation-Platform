import os
import sys
import time

# Ensure imports work from backend directory
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app.database import SessionLocal
from app.services.embedding_service import EmbeddingService
from app.services.vector_service import VectorService
from app.services.search_service import SearchService
from app.services.rag_service import RAGService

def run_test():
    print("Initializing services...")
    db = SessionLocal()
    embedding = EmbeddingService()
    vector = VectorService(dimension=384)
    search_service = SearchService(embedding, vector)
    rag = RAGService()
    
    query = "What is the purpose of HTML and CSS?"
    print(f"\nQuery: {query}")
    
    chunks, citations, latency = search_service.search(query, top_k=5, db=db)
    print(f"Retrieved {len(chunks)} chunks in {latency:.2f}ms\n")
    
    for c in chunks:
        print(f"- [RRF/Cross-Encoder Score: {c.similarity_score:.4f}] {c.document_name} Page {c.chunk_position}")
        
    print("\nCalling LLM...")
    answer, sources = rag.generate(query, chunks)
    print(f"\nLLM Response:\n{answer}")

if __name__ == "__main__":
    run_test()
