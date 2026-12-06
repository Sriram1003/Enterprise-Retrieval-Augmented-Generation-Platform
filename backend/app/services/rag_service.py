from __future__ import annotations

from app.config import get_settings
from app.schemas import RetrievedChunk, SourceCitation

settings = get_settings()


class RAGService:
    def __init__(self) -> None:
        self._provider = settings.llm_provider
        self._model = settings.llm_model

    def generate(self, query: str, chunks: list[RetrievedChunk], chat_history: list[dict[str, str]] = None) -> tuple[str, list[SourceCitation]]:
        context = self._format_context(chunks)
        prompt = self._build_prompt(query, context, chat_history or [])
        answer = self._call_llm(prompt)
        sources = [
            SourceCitation(
                document_id=c.document_id,
                document_name=c.document_name,
                chunk_id=c.chunk_id,
                chunk_position=c.chunk_position,
                similarity_score=c.similarity_score,
            )
            for c in chunks
        ]
        return answer, sources

    def _format_context(self, chunks: list[RetrievedChunk]) -> str:
        parts = []
        for c in chunks:
            parts.append(
                f"[Source: {c.document_name} | Page: {c.chunk_position} | Relevance Score: {c.similarity_score:.4f}]\n"
                f"\"{c.text}\""
            )
        return "\n\n".join(parts)

    def _build_prompt(self, query: str, context: str, chat_history: list[dict[str, str]]) -> str:
        history_str = ""
        if chat_history:
            parts = [f"{msg.get('role', 'user').upper()}: {msg.get('content', '')}" for msg in chat_history]
            history_str = "CHAT HISTORY:\n" + "\n".join(parts) + "\n\n"

        return (
            f"You are an expert AI research assistant. Your task is to answer user queries using ONLY the verified PDF document segments provided below.\n\n"
            f"### CONTEXT ORGANIZATION\n"
            f"The provided context consists of the top results retrieved via hybrid keyword-vector search and optimized by a cross-encoder reranker. Each segment is formatted as follows:\n"
            f"[Source: Document_Name.pdf | Page: X | Relevance Score: Y]\n"
            f"\"Text content from the document...\"\n\n"
            f"### STRICT GROUNDING RULES\n"
            f"1. TRUST ONLY THE CONTEXT: Answer the query using exclusively the provided context. If the context does not contain the answer, state clearly: \"I cannot find the answer in the provided documents.\" Do not use external knowledge.\n"
            f"2. NO SPECULATION: Never assume, extrapolate, or generalize facts. If a statement is not explicitly written in the context, it is considered untrue and unverified.\n"
            f"3. CONTRADICTIONS: If different segments contradict each other, present both facts alongside their respective source parameters.\n\n"
            f"### CITATION AND FORMATTING RULES\n"
            f"1. PAGE-LEVEL CITATIONS: Every factual claim, number, or statement you make MUST be immediately followed by an inline citation format: [Document_Name.pdf, p. X].\n"
            f"2. NO CITATION SEEPAGE: Do not group citations at the end of a paragraph. Cite immediately after the specific sentence or clause that contains the fact.\n"
            f"3. BIAS TO HIGH RELEVANCE: Prioritize information from segments with higher Relevance Scores, but verify consistency across pages.\n\n"
            f"### VERIFIABLE PROOF MATRIX\n"
            f"To prove to the user that your answer is 100% grounded and verifiable, you must conclude your response with a markdown table named \"Sources & Grounding Verification Table\".\n"
            f"Columns must be:\n\n"
            f"| Claim Made | Exact Quote from PDF | PDF Source & Page Number | Rerank Score |\n\n"
            f"### RESPONSE TEMPLATE\n"
            f"[Direct, concise answer using inline page-level citations]\n\n"
            f"### Sources & Grounding Verification Table\n\n"
            f"| Claim Made | Exact Quote from PDF | PDF Source & Page Number | Rerank Score |\n"
            f"|---|---|---|---|\n\n"
            f"### PROVIDED CONTEXT:\n"
            f"{context}\n\n"
            f"{history_str}"
            f"USER QUERY: {query}"
        )

    def _call_llm(self, prompt: str) -> str:
        if self._provider == "openai":
            return self._call_openai(prompt)
        elif self._provider == "ollama":
            return self._call_ollama(prompt)
        return self._call_gemini(prompt)

    def _call_ollama(self, prompt: str) -> str:
        import ollama
        try:
            client = ollama.Client(host=settings.ollama_base_url)
            response = client.chat(
                model=self._model,
                messages=[{"role": "user", "content": prompt}],
                options={"temperature": 0.1},
            )
            return response["message"]["content"] or ""
        except Exception as exc:
            return (
                f"Ollama service is unreachable at {settings.ollama_base_url} "
                f"({type(exc).__name__}: {exc}). Please ensure the Ollama daemon is running "
                f"and model '{self._model}' is pulled."
            )

    def _call_openai(self, prompt: str) -> str:
        import openai
        client = openai.OpenAI(api_key=settings.openai_api_key)
        try:
            response = client.chat.completions.create(
                model=self._model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1,
                max_tokens=1024,
            )
            return response.choices[0].message.content or ""
        except openai.RateLimitError as e:
            return "OpenAI API quota exceeded. Please check your billing details or add credits to your account. Meanwhile, here's the retrieved context:\n\n" + self._format_context([])

    def _call_gemini(self, prompt: str) -> str:
        import google.generativeai as genai
        from google.api_core import exceptions
        genai.configure(api_key=settings.gemini_api_key)
        model = genai.GenerativeModel(self._model)
        try:
            response = model.generate_content(prompt)
            return response.text or ""
        except exceptions.ResourceExhausted as e:
            if "quota" in str(e).lower() or "429" in str(e):
                return "Gemini API quota exceeded. Please check your billing details or add credits to your account. Meanwhile, here's the retrieved context:\n\n" + self._format_context([])
            raise
