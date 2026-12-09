"""Incident memory: past resolved incidents, searchable by meaning (RAG).

Embeddings run locally (all-MiniLM-L6-v2 through fastembed, ~90 MB, no API key).
Storage is a LangChain InMemoryVectorStore persisted to one JSON file.
"""
from datetime import datetime, timezone
from functools import lru_cache

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import InMemoryVectorStore

from incident_agent.config import MEMORY_FILE


class MiniLMEmbeddings(Embeddings):
    def __init__(self) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding("sentence-transformers/all-MiniLM-L6-v2")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


@lru_cache(maxsize=1)
def _embeddings() -> Embeddings:
    return MiniLMEmbeddings()


def _load_store() -> InMemoryVectorStore:
    if MEMORY_FILE.exists():
        return InMemoryVectorStore.load(str(MEMORY_FILE), _embeddings())
    return InMemoryVectorStore(_embeddings())


def remember_incident(summary: str, metadata: dict) -> None:
    store = _load_store()
    metadata = {**metadata, "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    store.add_documents([Document(page_content=summary, metadata=metadata)])
    MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    store.dump(str(MEMORY_FILE))


def find_similar(query: str, k: int = 2) -> list[tuple[Document, float]]:
    if not MEMORY_FILE.exists():
        return []
    return _load_store().similarity_search_with_score(query, k=k)
