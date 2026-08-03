from __future__ import annotations

from dataclasses import dataclass
from langchain_text_splitters import RecursiveCharacterTextSplitter


@dataclass(frozen=True)
class TextChunk:
    text: str
    position: int
    token_count: int


class ChunkingService:
    def __init__(self, chunk_size: int = 500, overlap: int = 100) -> None:
        if overlap >= chunk_size:
            raise ValueError("overlap must be smaller than chunk_size")
        
        # Original chunk_size was token-based. RecursiveCharacterTextSplitter is char-based.
        # We multiply by 4 as a rough heuristic for char count.
        self.chunk_size = chunk_size * 4
        self.overlap = overlap * 4
        
        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=self.chunk_size,
            chunk_overlap=self.overlap,
            length_function=len,
            separators=["\n\n", "\n", " ", ""],
        )

    def chunk(self, pages: list[tuple[int, str]]) -> list[TextChunk]:
        chunks: list[TextChunk] = []
        for page_number, text in pages:
            if not text.strip():
                continue
            
            split_texts = self.splitter.split_text(text)
            for chunk_text in split_texts:
                token_count = len(chunk_text.split())
                chunks.append(TextChunk(text=chunk_text, position=page_number, token_count=token_count))
                
        return chunks
