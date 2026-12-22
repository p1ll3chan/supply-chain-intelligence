from abc import ABC, abstractmethod
from typing import List, Optional
from sqlalchemy.orm import Session

from app.models.document import DocumentChunk
from app.core.config import get_settings


class EmbeddingProvider(ABC):
    """Abstract base class for embedding providers."""

    @abstractmethod
    def embed_text(self, text: str) -> List[float]:
        """Generate an embedding vector for the given text."""
        pass


class MockEmbeddingProvider(EmbeddingProvider):
    """
    Mock embedding provider for testing.
    Generates deterministic pseudo-embeddings based on text hash.
    """

    def embed_text(self, text: str) -> List[float]:
        import hashlib
        hash_bytes = hashlib.md5(text.encode()).digest()

        embedding = []
        for i in range(8):
            byte_val = hash_bytes[i % len(hash_bytes)]
            embedding.append((byte_val / 255.0) * 2 - 1)

        return embedding


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """
    Real embedding provider using OpenAI's text-embedding-3-small model.
    Generates 1536-dimensional vectors for semantic search.
    """

    def __init__(self, client=None, model: Optional[str] = None):
        """Defaults to OpenAI; pass an OpenAI-compatible client (e.g. OpenRouter) and model."""
        if client is None:
            settings = get_settings()
            if not settings.OPENAI_API_KEY:
                raise ValueError("OPENAI_API_KEY is required for OpenAI embeddings")
            import openai
            client, model = openai.OpenAI(api_key=settings.OPENAI_API_KEY), settings.OPENAI_EMBEDDING_MODEL
        self._client = client
        self._model = model

    def embed_text(self, text: str) -> List[float]:
        response = self._client.embeddings.create(
            model=self._model,
            input=text,
        )
        return response.data[0].embedding


def get_embedding_provider() -> EmbeddingProvider:
    """
    Factory function: returns OpenAI provider if API key is set, else mock.
    """
    settings = get_settings()
    from app.services.ai_client import openrouter_client
    routed = openrouter_client("embedding")
    if routed:
        return OpenAIEmbeddingProvider(*routed)
    if settings.OPENAI_API_KEY:
        try:
            return OpenAIEmbeddingProvider()
        except Exception:
            return MockEmbeddingProvider()
    return MockEmbeddingProvider()


def generate_embeddings(
    db: Session,
    provider: EmbeddingProvider,
    document_id: int,
) -> None:
    """
    Generate embeddings for all chunks of a document.
    """
    chunks = (
        db.query(DocumentChunk)
        .filter(DocumentChunk.document_id == document_id)
        .all()
    )

    for chunk in chunks:
        embedding = provider.embed_text(chunk.content)
        chunk.embedding = embedding

    db.commit()
