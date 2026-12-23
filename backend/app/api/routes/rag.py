from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from typing import List

from app.database.session import get_db
from app.models.supplier import Supplier
from app.models.document import Document
from app.schemas.document import DocumentIngest, DocumentResponse, RAGQuery, IntelligenceReport
from app.services.document_ingestion import ingest_document, get_documents_for_supplier
from app.services.embedding import get_embedding_provider, generate_embeddings
from app.services.vector_search import search_similar_chunks
from app.services.rag import get_llm_provider, generate_supplier_intelligence
from app.services.web_search import get_web_search_provider

router = APIRouter(prefix="/suppliers", tags=["RAG Intelligence"])

# Initialize providers dynamically based on config
embedding_provider = get_embedding_provider()
llm_provider = get_llm_provider()
web_search_provider = get_web_search_provider()


@router.post("/documents", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
def ingest_supplier_document(doc_in: DocumentIngest, db: Session = Depends(get_db)):
    """
    Ingest a document for a supplier.
    The document will be chunked and stored for vector search.
    """
    supplier = db.query(Supplier).filter(Supplier.id == doc_in.supplier_id).first()
    if not supplier:
        raise HTTPException(status_code=404, detail=f"Supplier {doc_in.supplier_id} not found.")

    try:
        document = ingest_document(
            db=db,
            supplier_id=doc_in.supplier_id,
            title=doc_in.title,
            source_type=doc_in.source_type,
            content=doc_in.content,
            metadata=doc_in.metadata,
        )

        # Generate embeddings for the document
        generate_embeddings(db, embedding_provider, document.id)

        return document
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to ingest document: {str(e)}")


@router.get("/{supplier_id}/documents", response_model=List[DocumentResponse])
def list_supplier_documents(supplier_id: int, db: Session = Depends(get_db)):
    """
    List all documents for a given supplier.
    """
    supplier = db.query(Supplier).filter(Supplier.id == supplier_id).first()
    if not supplier:
        raise HTTPException(status_code=404, detail=f"Supplier {supplier_id} not found.")

    documents = get_documents_for_supplier(db, supplier_id)
    return documents


@router.post("/{supplier_id}/query", response_model=IntelligenceReport)
def query_supplier_intelligence(supplier_id: int, query_in: RAGQuery, request: Request, db: Session = Depends(get_db)):
    """
    Query supplier intelligence using RAG.
    Combines quantitative supplier data with relevant document context and live web intelligence.
    """
    from app import billing
    from app.services.rag import MockLLMProvider
    billing.require_feature(db, "ai_supplier_intelligence")
    provider = _report_llm(db)
    if not isinstance(provider, MockLLMProvider):
        billing.consume(db, "ai_requests_per_month")
        db.commit()
    from app.services import ai_usage
    try:
        with ai_usage.logged(db, "supplier_report", provider, request.state.org.user.id,
                             offline=isinstance(provider, MockLLMProvider)):
            result = generate_supplier_intelligence(
                db=db,
                supplier_id=supplier_id,
                query=query_in.query,
                embedding_provider=embedding_provider,
                llm_provider=provider,
                web_search_provider=web_search_provider,
                top_k=query_in.top_k,
            )
        return result
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Intelligence query failed: {str(e)}")


@router.post("/{supplier_id}/search")
def search_supplier_documents(
    supplier_id: int,
    query_in: RAGQuery,
    db: Session = Depends(get_db),
):
    """
    Search for relevant document chunks for a supplier.
    """
    supplier = db.query(Supplier).filter(Supplier.id == supplier_id).first()
    if not supplier:
        raise HTTPException(status_code=404, detail=f"Supplier {supplier_id} not found.")

    results = search_similar_chunks(
        db=db,
        query=query_in.query,
        embedding_provider=embedding_provider,
        supplier_id=supplier_id,
        top_k=query_in.top_k,
    )

    return {"results": results, "total": len(results)}


def _report_llm(db: Session):
    """The platform's report model, unless the organization turned AI off or chose another."""
    from app.services.rag import MockLLMProvider
    from app.tenancy import preferences
    ai = preferences.of(db).ai
    if not ai.enabled:
        return MockLLMProvider()
    if ai.report_model:
        return get_llm_provider(model=ai.report_model)
    return llm_provider
