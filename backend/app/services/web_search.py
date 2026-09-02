from typing import List, Dict, Any, Optional
from abc import ABC, abstractmethod

from app.core.config import get_settings


class WebSearchProvider(ABC):
    """Abstract base class for web search providers."""

    @abstractmethod
    def search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """
        Search the web for information.

        Returns list of dicts with keys: title, content, url, score
        """
        pass


class TavilyWebSearchProvider(WebSearchProvider):
    """
    Real web search provider using Tavily API.
    Optimized for AI/RAG use cases — returns structured content.
    """

    def __init__(self):
        settings = get_settings()
        if not settings.TAVILY_API_KEY:
            raise ValueError("TAVILY_API_KEY is required for Tavily web search")
        from tavily import TavilyClient
        self._client = TavilyClient(api_key=settings.TAVILY_API_KEY)

    def search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        response = self._client.search(
            query=query,
            max_results=max_results,
            search_depth="advanced",
            include_answer=True,
        )
        results = []
        for item in response.get("results", []):
            results.append({
                "title": item.get("title", ""),
                "content": item.get("content", ""),
                "url": item.get("url", ""),
                "score": item.get("score", 0.0),
            })
        return results


class MockWebSearchProvider(WebSearchProvider):
    """
    Mock web search provider for testing.
    Returns empty results — used when TAVILY_API_KEY is not set.
    """

    def search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        return []


def get_web_search_provider() -> WebSearchProvider:
    """
    Factory function: returns Tavily provider if API key is set, else mock.
    """
    settings = get_settings()
    if settings.TAVILY_API_KEY and settings.RAG_WEB_SEARCH_ENABLED:
        try:
            return TavilyWebSearchProvider()
        except Exception:
            return MockWebSearchProvider()
    return MockWebSearchProvider()
