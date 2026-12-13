import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from datetime import date

from app.models.component import Component
from app.models.supplier import Supplier, SupplierComponent
from app.models.document import Document, DocumentChunk
from app.services.document_ingestion import chunk_text, ingest_document
from app.services.embedding import MockEmbeddingProvider
from app.services.vector_search import cosine_similarity


def create_mock_supplier(db: Session, name="Test Supplier"):
    supplier = Supplier(
        supplier_name=name,
        website=f"https://{name.lower().replace(' ', '')}.example.com",
        contact_email=f"sales@{name.lower().replace(' ', '')}.example.com",
        contact_phone="+1-800-555-0199",
        location="Shenzhen, China",
    )
    db.add(supplier)
    db.commit()
    db.refresh(supplier)
    return supplier


# Test documents with controlled content
TEST_DOCUMENTS = [
    {
        "title": "Supplier Alpha News Report",
        "source_type": "news",
        "content": (
            "Supplier Alpha has been recognized as a leading manufacturer in the semiconductor industry. "
            "Recent reports indicate strong financial performance with revenue growth of 15% year-over-year. "
            "The company has invested heavily in sustainable manufacturing practices. "
            "However, some industry analysts have raised concerns about their lead times during peak demand periods."
        ),
    },
    {
        "title": "Supplier Alpha Customer Review",
        "source_type": "review",
        "content": (
            "Customer feedback for Supplier Alpha has been generally positive. "
            "Quality scores consistently rank above 8 out of 10. "
            "Delivery reliability has improved over the past quarter. "
            "Some customers have noted that communication could be more responsive."
        ),
    },
    {
        "title": "Supplier Beta News Report",
        "source_type": "news",
        "content": (
            "Supplier Beta is a newer entrant to the market but has shown impressive growth. "
            "Their pricing is competitive and they offer flexible payment terms. "
            "The company has a strong sustainability program with ISO 14001 certification. "
            "Lead times are shorter than industry average at 7-10 days."
        ),
    },
]


class TestDocumentIngestion:
    def test_ingest_document_success(self, client: TestClient, db: Session):
        """Test successful document ingestion."""
        supplier = create_mock_supplier(db, name="Ingest Supplier")

        response = client.post(
            "/api/v1/suppliers/documents",
            json={
                "supplier_id": supplier.id,
                "title": "Test Document",
                "source_type": "news",
                "content": "This is test content for ingestion.",
            },
        )
        assert response.status_code == 201

        data = response.json()
        assert data["supplier_id"] == supplier.id
        assert data["title"] == "Test Document"
        assert data["source_type"] == "news"
        assert "id" in data
        assert "ingested_at" in data

    def test_ingest_document_invalid_supplier(self, client: TestClient, db: Session):
        """Test ingestion with invalid supplier returns 404."""
        response = client.post(
            "/api/v1/suppliers/documents",
            json={
                "supplier_id": 9999,
                "title": "Test Document",
                "source_type": "news",
                "content": "Content.",
            },
        )
        assert response.status_code == 404

    def test_ingest_document_empty_title(self, client: TestClient, db: Session):
        """Test ingestion with empty title returns 422."""
        supplier = create_mock_supplier(db, name="Empty Title Supplier")

        response = client.post(
            "/api/v1/suppliers/documents",
            json={
                "supplier_id": supplier.id,
                "title": "",
                "source_type": "news",
                "content": "Content.",
            },
        )
        assert response.status_code == 422

    def test_ingest_document_invalid_source_type(self, client: TestClient, db: Session):
        """Test ingestion with invalid source type returns 422."""
        supplier = create_mock_supplier(db, name="Invalid Type Supplier")

        response = client.post(
            "/api/v1/suppliers/documents",
            json={
                "supplier_id": supplier.id,
                "title": "Test",
                "source_type": "invalid_type",
                "content": "Content.",
            },
        )
        assert response.status_code == 422


class TestDocumentChunking:
    def test_chunk_text_basic(self):
        """Test basic text chunking."""
        text = "This is a test sentence. " * 50
        chunks = chunk_text(text, chunk_size=100, overlap=20)
        assert len(chunks) > 1
        assert all(len(chunk) <= 120 for chunk in chunks)

    def test_chunk_text_empty(self):
        """Test chunking empty text."""
        chunks = chunk_text("")
        assert chunks == []

    def test_chunk_text_short(self):
        """Test chunking text shorter than chunk size."""
        text = "Short text."
        chunks = chunk_text(text, chunk_size=100, overlap=20)
        assert len(chunks) == 1
        assert chunks[0] == text


class TestRetrievalRelevance:
    def test_search_returns_relevant_chunks(self, client: TestClient, db: Session):
        """Test that search returns relevant document chunks."""
        supplier = create_mock_supplier(db, name="Search Supplier")

        # Ingest test documents
        for doc in TEST_DOCUMENTS[:2]:
            client.post(
                "/api/v1/suppliers/documents",
                json={
                    "supplier_id": supplier.id,
                    "title": doc["title"],
                    "source_type": doc["source_type"],
                    "content": doc["content"],
                },
            )

        # Search for quality-related content
        response = client.post(
            f"/api/v1/suppliers/{supplier.id}/search",
            json={"query": "quality scores", "top_k": 3},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] > 0
        # Should find content about quality scores
        assert any("quality" in r["content"].lower() for r in data["results"])


class TestSupplierFiltering:
    def test_search_filtered_by_supplier(self, client: TestClient, db: Session):
        """Test that search results are filtered by supplier."""
        supplier1 = create_mock_supplier(db, name="Filter Supplier One")
        supplier2 = create_mock_supplier(db, name="Filter Supplier Two")

        # Ingest document for supplier1 only
        client.post(
            "/api/v1/suppliers/documents",
            json={
                "supplier_id": supplier1.id,
                "title": "Supplier One Doc",
                "source_type": "news",
                "content": "This document is specifically about Supplier One.",
            },
        )

        # Search for supplier1
        response1 = client.post(
            f"/api/v1/suppliers/{supplier1.id}/search",
            json={"query": "Supplier One", "top_k": 5},
        )
        assert response1.status_code == 200
        data1 = response1.json()
        assert data1["total"] > 0

        # Search for supplier2 (should not find supplier1's document)
        response2 = client.post(
            f"/api/v1/suppliers/{supplier2.id}/search",
            json={"query": "Supplier One", "top_k": 5},
        )
        assert response2.status_code == 200
        data2 = response2.json()
        assert data2["total"] == 0


class TestMissingContext:
    def test_query_with_no_documents(self, client: TestClient, db: Session):
        """Test query when no documents exist for supplier."""
        supplier = create_mock_supplier(db, name="No Docs Supplier")

        response = client.post(
            f"/api/v1/suppliers/{supplier.id}/query",
            json={"query": "What are the risks?"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["retrieved_chunks_count"] == 0
        # No AI model in tests, so the report is built from data we hold
        assert "Relevant External Intelligence:**\nNone available." in data["report"]
        assert "No score has been calculated" in data["report"]

    def test_query_nonexistent_supplier(self, client: TestClient, db: Session):
        """Test query for nonexistent supplier returns 404."""
        response = client.post(
            "/api/v1/suppliers/9999/query",
            json={"query": "Tell me about this supplier."},
        )
        assert response.status_code == 404


class TestLLMMocking:
    def test_llm_produces_structured_report(self, client: TestClient, db: Session):
        """Test that the LLM produces a structured intelligence report."""
        supplier = create_mock_supplier(db, name="Report Supplier")

        # Ingest a document
        client.post(
            "/api/v1/suppliers/documents",
            json={
                "supplier_id": supplier.id,
                "title": "Risk Assessment",
                "source_type": "news",
                "content": (
                    "Supplier has faced supply chain disruptions in the past. "
                    "Lead times have been inconsistent. Quality control is generally good."
                ),
            },
        )

        # Query about risks
        response = client.post(
            f"/api/v1/suppliers/{supplier.id}/query",
            json={"query": "What are the risks?"},
        )
        assert response.status_code == 200

        data = response.json()
        report = data["report"]

        # Verify report contains required sections
        assert "Quantitative Score Summary" in report
        assert "Relevant External Intelligence" in report
        assert "Identified Risks" in report
        assert "Potential Advantages" in report
        assert "Limitations" in report
        assert "Recommendation" in report

        # Verify facts vs interpretation distinction
        assert "FACT" in report
        assert "INTERPRETATION" in report


class TestSourceReferences:
    def test_sources_returned_in_report(self, client: TestClient, db: Session):
        """Test that source references are returned in the intelligence report."""
        supplier = create_mock_supplier(db, name="Source Supplier")

        # Ingest multiple documents
        for doc in TEST_DOCUMENTS[:2]:
            client.post(
                "/api/v1/suppliers/documents",
                json={
                    "supplier_id": supplier.id,
                    "title": doc["title"],
                    "source_type": doc["source_type"],
                    "content": doc["content"],
                },
            )

        # Query
        response = client.post(
            f"/api/v1/suppliers/{supplier.id}/query",
            json={"query": "quality and performance"},
        )
        assert response.status_code == 200

        data = response.json()
        assert "sources" in data
        assert len(data["sources"]) > 0

        # Verify source structure
        for source in data["sources"]:
            assert "document_id" in source
            assert "title" in source
            assert "source_type" in source


class TestCosineSimilarity:
    def test_cosine_similarity_identical(self):
        """Test cosine similarity with identical vectors."""
        vec = [1.0, 0.0, 0.0]
        assert cosine_similarity(vec, vec) == pytest.approx(1.0)

    def test_cosine_similarity_orthogonal(self):
        """Test cosine similarity with orthogonal vectors."""
        vec_a = [1.0, 0.0]
        vec_b = [0.0, 1.0]
        assert cosine_similarity(vec_a, vec_b) == pytest.approx(0.0)

    def test_cosine_similarity_empty(self):
        """Test cosine similarity with empty vectors."""
        assert cosine_similarity([], []) == 0.0
        assert cosine_similarity([1.0], []) == 0.0
