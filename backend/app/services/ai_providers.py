"""Lazily created, process-wide AI providers (real when keys are configured, mock otherwise)."""
from functools import lru_cache

from app.services.embedding import EmbeddingProvider, get_embedding_provider
from app.services.rag import LLMProvider, MockLLMProvider, get_llm_provider


@lru_cache()
def embedding() -> EmbeddingProvider:
    return get_embedding_provider()


@lru_cache()
def llm() -> LLMProvider:
    return get_llm_provider()


def llm_is_real() -> bool:
    return not isinstance(llm(), MockLLMProvider)
