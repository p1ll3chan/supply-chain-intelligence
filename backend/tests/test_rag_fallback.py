"""
When an outside AI or search service fails, supplier intelligence degrades
with a notice instead of returning a 500.
"""
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.api.routes.rag as rag_routes
from app.models.score import SupplierScore
from app.models.component import Component
from datetime import date
from app.models.supplier import Supplier
from app.services.embedding import MockEmbeddingProvider
from app.services.rag import (
    LLMProvider,
    MockLLMProvider,
    _describe_failure,
    build_offline_report,
    generate_supplier_intelligence,
)


class FakeAPIError(Exception):
    """Shaped like openai.APIStatusError: status_code plus the decoded error body."""

    def __init__(self, status_code, body=None):
        super().__init__(f"Error code: {status_code} - {body}")
        self.status_code = status_code
        self.body = body


OUT_OF_CREDITS = FakeAPIError(
    429, {"message": "You have no credits remaining.", "type": "insufficient_quota",
          "code": "credit_balance_exhausted"},
)


class WorkingLLM(LLMProvider):
    """Stands in for a configured, healthy AI model."""

    def generate_response(self, prompt: str) -> str:
        return "real analysis"


class FailingLLM(LLMProvider):
    def generate_response(self, prompt: str) -> str:
        raise OUT_OF_CREDITS


class FailingEmbeddings(MockEmbeddingProvider):
    def embed_text(self, text):
        raise OUT_OF_CREDITS


class FailingWebSearch:
    def search(self, query, max_results=5):
        raise FakeAPIError(503)


def _scored_supplier(db: Session) -> Supplier:
    supplier = Supplier(supplier_name="Fallback Supplier", location="Pune, India")
    db.add(supplier)
    db.commit()
    db.refresh(supplier)
    component = Component(component_name="Brake Pad", component_category="Brakes", quantity_required=100,
                          unit="pcs", required_date=date(2027, 1, 15))
    db.add(component)
    db.flush()
    db.add(SupplierScore(
        supplier_id=supplier.id, component_id=component.id, final_score=86.68,
        normalized_scores={"quality_score": 89.36, "lead_time_score": 40.0},
        weights={},
    ))
    db.commit()
    return supplier


def test_llm_failure_returns_offline_report_with_notice(db: Session):
    supplier = _scored_supplier(db)
    result = generate_supplier_intelligence(
        db, supplier.id, "What are the risks?",
        embedding_provider=MockEmbeddingProvider(), llm_provider=FailingLLM(),
    )
    assert result["notices"] == [
        "AI analysis unavailable (provider account is out of credits). "
        "Showing an offline summary built from the supplier's scores."
    ]
    assert "FACT: Fallback Supplier has a final score of 86.68/100." in result["report"]
    assert "FACT: Scored below 60: lead time score (40.00)." in result["report"]
    assert "FACT: No metric at 90 or above. Highest is quality score (89.36)." in result["report"]
    # The offline report must not invent outside facts the way MockLLMProvider does
    assert "industry reports" not in result["report"]


def test_mock_llm_is_replaced_by_score_report(db: Session):
    """No AI configured: the canned mock text never reaches the user."""
    supplier = _scored_supplier(db)
    result = generate_supplier_intelligence(
        db, supplier.id, "What are the risks?",
        embedding_provider=MockEmbeddingProvider(), llm_provider=MockLLMProvider(),
    )
    assert result["notices"] == [
        "AI analysis is not configured. Showing a summary built from the supplier's scores."
    ]
    assert "86.68/100" in result["report"]
    assert "competitive position in the market" not in result["report"]


def test_embedding_and_web_failures_still_produce_report(db: Session):
    supplier = _scored_supplier(db)
    result = generate_supplier_intelligence(
        db, supplier.id, "What are the risks?",
        embedding_provider=FailingEmbeddings(), llm_provider=WorkingLLM(),
        web_search_provider=FailingWebSearch(),
    )
    assert result["report"] == "real analysis"
    assert result["retrieved_chunks_count"] == 0
    assert result["web_sources"] == []
    assert result["notices"] == [
        "Document search unavailable (provider account is out of credits).",
        "Web search unavailable (provider is having an outage).",
    ]


def test_successful_query_has_no_notices(db: Session):
    supplier = _scored_supplier(db)
    result = generate_supplier_intelligence(
        db, supplier.id, "What are the risks?",
        embedding_provider=MockEmbeddingProvider(), llm_provider=WorkingLLM(),
    )
    assert result["notices"] == []
    assert result["report"] == "real analysis"


def test_query_endpoint_returns_200_when_llm_out_of_credits(
    client: TestClient, db: Session, monkeypatch,
):
    supplier = _scored_supplier(db)
    monkeypatch.setattr(rag_routes, "llm_provider", FailingLLM())
    response = client.post(f"/api/v1/suppliers/{supplier.id}/query", json={"query": "risks?"})
    assert response.status_code == 200
    data = response.json()
    assert data["notices"] and "out of credits" in data["notices"][0]
    # Raw provider payloads never reach the UI
    assert "credit_balance_exhausted" not in response.text


def test_describe_failure_messages():
    assert _describe_failure(FakeAPIError(429, {"type": "rate_limit"})) == "provider rate limit reached"
    assert _describe_failure(FakeAPIError(401)) == "provider rejected the API key"
    assert _describe_failure(ConnectionError()) == "could not reach the provider"
    assert _describe_failure(ValueError("boom")) == "provider error"


def test_offline_report_without_scores():
    report = build_offline_report({"supplier_name": "New Co"}, [], [])
    assert "No score has been calculated for New Co yet." in report
    assert "No scores yet, so no score-based risks can be shown." in report
    assert "INTERPRETATION: Score this supplier before deciding." in report
