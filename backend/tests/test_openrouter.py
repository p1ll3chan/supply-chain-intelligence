"""
OpenRouter wiring: with a key, each AI job gets its own model; without one, nothing changes.
No network: the clients are only constructed, and report generation uses a stub client.
"""
import pytest

from app.core.config import get_settings
from app.services.agent.agent import OpenAIToolCallingLLM, default_llm
from app.services.embedding import MockEmbeddingProvider, OpenAIEmbeddingProvider, get_embedding_provider
from app.services.rag import MockLLMProvider, OpenAILLMProvider, generate_supplier_intelligence, get_llm_provider
from tests.test_platform import world  # noqa: F401  (fixture)


@pytest.fixture()
def openrouter(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(s, "LLM_PROVIDER", "auto")
    return s


def test_each_job_uses_its_own_openrouter_model(openrouter):
    report = get_llm_provider()
    agent = default_llm()
    embed = get_embedding_provider()

    assert isinstance(report, OpenAILLMProvider) and report.model_label == "anthropic/claude-haiku-5.5"
    assert isinstance(agent, OpenAIToolCallingLLM) and agent.model == "anthropic/claude-sonnet-5.5"
    assert isinstance(embed, OpenAIEmbeddingProvider) and embed._model == "openai/text-embedding-3-small"
    # All three talk to OpenRouter, identified only by a generic app name
    for client in (report._client, agent.client, embed._client):
        assert str(client.base_url).startswith("https://openrouter.ai/api/v1")
        assert client._custom_headers.get("X-Title") == "Supply Chain Intelligence"


def test_models_can_be_changed_per_job(openrouter, monkeypatch):
    monkeypatch.setattr(openrouter, "OPENROUTER_AGENT_MODEL", "openai/gpt-6-luna")
    assert default_llm().model == "openai/gpt-6-luna"


def test_without_a_key_behaviour_is_unchanged(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "OPENROUTER_API_KEY", "")
    monkeypatch.setattr(s, "LLM_PROVIDER", "auto")
    assert isinstance(get_llm_provider(), MockLLMProvider)
    assert default_llm() is None                       # agent runs its built-in playbook
    assert isinstance(get_embedding_provider(), MockEmbeddingProvider)


def test_mock_setting_forces_offline_reports_even_with_a_key(openrouter, monkeypatch):
    monkeypatch.setattr(openrouter, "LLM_PROVIDER", "mock")
    assert isinstance(get_llm_provider(), MockLLMProvider)


class _StubChat:
    def __init__(self, text):
        self.text = text

    @property
    def chat(self):
        return self

    @property
    def completions(self):
        return self

    def create(self, **kwargs):
        self.kwargs = kwargs
        msg = type("M", (), {"content": self.text})()
        return type("R", (), {"choices": [type("C", (), {"message": msg})()]})()


def test_report_says_which_model_wrote_it(db, world):
    stub = _StubChat("**Recommendation:** INTERPRETATION: Shortlist.")
    llm = OpenAILLMProvider(stub, "anthropic/claude-haiku-5.5")
    result = generate_supplier_intelligence(db, world["near"].id, "risks?",
                                            embedding_provider=MockEmbeddingProvider(), llm_provider=llm)
    assert result["generated_by"] == "anthropic/claude-haiku-5.5"
    assert result["notices"] == [] and stub.kwargs["model"] == "anthropic/claude-haiku-5.5"

    offline = generate_supplier_intelligence(db, world["near"].id, "risks?",
                                             embedding_provider=MockEmbeddingProvider(), llm_provider=MockLLMProvider())
    assert offline["generated_by"] is None
