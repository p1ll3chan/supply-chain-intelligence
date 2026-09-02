"""Tests for RAG providers: OpenAI embeddings, OpenAI LLM, Tavily web search."""
import pytest
from unittest.mock import patch, MagicMock
from app.services.embedding import MockEmbeddingProvider, OpenAIEmbeddingProvider, get_embedding_provider
from app.services.rag import MockLLMProvider, OpenAILLMProvider, get_llm_provider, build_rag_prompt
from app.services.web_search import MockWebSearchProvider, TavilyWebSearchProvider, get_web_search_provider


# ── Embedding Provider Tests ────────────────────────────────────────

class TestMockEmbeddingProvider:
    def test_returns_8_dim_vector(self):
        provider = MockEmbeddingProvider()
        result = provider.embed_text("hello world")
        assert len(result) == 8

    def test_deterministic(self):
        provider = MockEmbeddingProvider()
        a = provider.embed_text("same text")
        b = provider.embed_text("same text")
        assert a == b

    def test_different_texts_different_vectors(self):
        provider = MockEmbeddingProvider()
        a = provider.embed_text("text one")
        b = provider.embed_text("text two")
        assert a != b


class TestOpenAIEmbeddingProvider:
    @patch("openai.OpenAI")
    def test_embed_text_calls_api(self, mock_openai_cls):
        mock_client = MagicMock()
        mock_openai_cls.return_value = mock_client
        mock_response = MagicMock()
        mock_response.data = [MagicMock(embedding=[0.1] * 1536)]
        mock_client.embeddings.create.return_value = mock_response

        with patch("app.services.embedding.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(OPENAI_API_KEY="sk-test", OPENAI_EMBEDDING_MODEL="text-embedding-3-small")
            provider = OpenAIEmbeddingProvider()
            result = provider.embed_text("test text")

        assert len(result) == 1536
        mock_client.embeddings.create.assert_called_once_with(
            model="text-embedding-3-small",
            input="test text",
        )

    @patch("app.services.embedding.get_settings")
    def test_raises_without_api_key(self, mock_settings):
        mock_settings.return_value = MagicMock(OPENAI_API_KEY="")
        with pytest.raises(ValueError, match="OPENAI_API_KEY"):
            OpenAIEmbeddingProvider()


class TestGetEmbeddingProvider:
    @patch("app.services.embedding.get_settings")
    def test_returns_mock_when_no_key(self, mock_settings):
        mock_settings.return_value = MagicMock(OPENAI_API_KEY="")
        provider = get_embedding_provider()
        assert isinstance(provider, MockEmbeddingProvider)

    @patch("app.services.embedding.OpenAIEmbeddingProvider")
    @patch("app.services.embedding.get_settings")
    def test_returns_openai_when_key_set(self, mock_settings, mock_cls):
        mock_settings.return_value = MagicMock(OPENAI_API_KEY="sk-test")
        mock_cls.return_value = MagicMock(spec=OpenAIEmbeddingProvider)
        provider = get_embedding_provider()
        assert isinstance(provider, MagicMock)


# ── LLM Provider Tests ─────────────────────────────────────────────

class TestMockLLMProvider:
    def test_returns_structured_response(self):
        provider = MockLLMProvider()
        result = provider.generate_response("Analyze risks for this supplier")
        assert "Quantitative Score Summary" in result

    def test_no_intelligence_response(self):
        provider = MockLLMProvider()
        result = provider.generate_response("NO EXTERNAL INTELLIGENCE AVAILABLE")
        assert "NO EXTERNAL INTELLIGENCE AVAILABLE" in result


class TestOpenAILLMProvider:
    @patch("openai.OpenAI")
    def test_generate_response_calls_api(self, mock_openai_cls):
        mock_client = MagicMock()
        mock_openai_cls.return_value = mock_client
        mock_response = MagicMock()
        mock_response.choices = [MagicMock(message=MagicMock(content="Test report"))]
        mock_client.chat.completions.create.return_value = mock_response

        with patch("app.services.rag.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(OPENAI_API_KEY="sk-test", OPENAI_MODEL="gpt-4o-mini")
            provider = OpenAILLMProvider()
            result = provider.generate_response("test prompt")

        assert result == "Test report"
        mock_client.chat.completions.create.assert_called_once()

    @patch("app.services.rag.get_settings")
    def test_raises_without_api_key(self, mock_settings):
        mock_settings.return_value = MagicMock(OPENAI_API_KEY="")
        with pytest.raises(ValueError, match="OPENAI_API_KEY"):
            OpenAILLMProvider()


class TestGetLLMProvider:
    @patch("app.services.rag.get_settings")
    def test_returns_mock_when_no_key(self, mock_settings):
        mock_settings.return_value = MagicMock(OPENAI_API_KEY="")
        provider = get_llm_provider()
        assert isinstance(provider, MockLLMProvider)


# ── Web Search Provider Tests ───────────────────────────────────────

class TestMockWebSearchProvider:
    def test_returns_empty(self):
        provider = MockWebSearchProvider()
        results = provider.search("test query")
        assert results == []


class TestTavilyWebSearchProvider:
    @patch("tavily.TavilyClient")
    def test_search_calls_api(self, mock_tavily_cls):
        mock_client = MagicMock()
        mock_tavily_cls.return_value = mock_client
        mock_client.search.return_value = {
            "results": [
                {"title": "Test Article", "content": "Test content", "url": "https://example.com", "score": 0.95}
            ]
        }

        with patch("app.services.web_search.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(TAVILY_API_KEY="tvly-test", RAG_WEB_SEARCH_ENABLED=True)
            provider = TavilyWebSearchProvider()
            results = provider.search("Murata Manufacturing risks", max_results=3)

        assert len(results) == 1
        assert results[0]["title"] == "Test Article"
        assert results[0]["url"] == "https://example.com"
        mock_client.search.assert_called_once_with(
            query="Murata Manufacturing risks",
            max_results=3,
            search_depth="advanced",
            include_answer=True,
        )

    @patch("app.services.web_search.get_settings")
    def test_raises_without_api_key(self, mock_settings):
        mock_settings.return_value = MagicMock(TAVILY_API_KEY="")
        with pytest.raises(ValueError, match="TAVILY_API_KEY"):
            TavilyWebSearchProvider()


class TestGetWebSearchProvider:
    @patch("app.services.web_search.get_settings")
    def test_returns_mock_when_no_key(self, mock_settings):
        mock_settings.return_value = MagicMock(TAVILY_API_KEY="", RAG_WEB_SEARCH_ENABLED=True)
        provider = get_web_search_provider()
        assert isinstance(provider, MockWebSearchProvider)

    @patch("app.services.web_search.get_settings")
    def test_returns_mock_when_disabled(self, mock_settings):
        mock_settings.return_value = MagicMock(TAVILY_API_KEY="tvly-test", RAG_WEB_SEARCH_ENABLED=False)
        provider = get_web_search_provider()
        assert isinstance(provider, MockWebSearchProvider)


# ── RAG Prompt Builder Tests ────────────────────────────────────────

class TestBuildRagPrompt:
    def test_includes_supplier_context(self):
        prompt = build_rag_prompt(
            query="What are the risks?",
            supplier_context={"supplier_name": "Murata", "location": "Kyoto", "website": "murata.com", "final_score": 85.0},
            retrieved_chunks=[],
        )
        assert "Murata" in prompt
        assert "Kyoto" in prompt
        assert "85.00" in prompt

    def test_includes_web_results(self):
        web_results = [{"title": "Murata Review", "content": "Good quality", "url": "https://example.com/review"}]
        prompt = build_rag_prompt(
            query="quality review",
            supplier_context={"supplier_name": "Murata"},
            retrieved_chunks=[],
            web_results=web_results,
        )
        assert "LIVE WEB INTELLIGENCE" in prompt
        assert "Murata Review" in prompt
        assert "https://example.com/review" in prompt

    def test_no_intelligence_message(self):
        prompt = build_rag_prompt(
            query="test",
            supplier_context={"supplier_name": "Test"},
            retrieved_chunks=[],
            web_results=[],
        )
        assert "NO EXTERNAL INTELLIGENCE AVAILABLE" in prompt

    def test_includes_local_chunks(self):
        chunks = [{"document_title": "Assessment", "source_type": "pdf", "content": "High quality supplier"}]
        prompt = build_rag_prompt(
            query="test",
            supplier_context={"supplier_name": "Test"},
            retrieved_chunks=chunks,
        )
        assert "INTERNAL DOCUMENTS" in prompt
        assert "High quality supplier" in prompt
