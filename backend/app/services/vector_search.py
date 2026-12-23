from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
import math

from app.models.document import Document, DocumentChunk
from app.models.supplier import Supplier
from app.services.embedding import EmbeddingProvider
from app.tenancy import get_tenant


def cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    """Calculate cosine similarity between two vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0

    dot_product = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))

    if norm_a == 0 or norm_b == 0:
        return 0.0

    return dot_product / (norm_a * norm_b)


def search_similar_chunks(
    db: Session,
    query: str,
    embedding_provider: EmbeddingProvider,
    supplier_id: Optional[int] = None,
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """
    Search for document chunks similar to the query.

    Args:
        db: Database session
        query: The search query
        embedding_provider: Provider for generating embeddings
        supplier_id: Optional filter by supplier
        top_k: Number of top results to return

    Returns:
        List of dictionaries with chunk info and similarity score
    """
    # Generate query embedding
    query_embedding = embedding_provider.embed_text(query)

    # Get all chunks (optionally filtered by supplier)
    query_obj = db.query(DocumentChunk).join(Document)

    if supplier_id is not None:
        query_obj = query_obj.filter(Document.supplier_id == supplier_id)

    chunks = query_obj.all()
    org = get_tenant(db)

    # Calculate similarity scores
    results = []
    for chunk in chunks:
        if chunk.embedding is None:
            continue
        # Belt and braces: the query is already scoped to the organization, but text handed to
        # an AI model is checked again so a scoping bug can never leak another tenant's documents.
        if org is not None and chunk.organization_id != org:
            continue

        similarity = cosine_similarity(query_embedding, chunk.embedding)

        # Get document info
        document = db.query(Document).filter(Document.id == chunk.document_id).first()

        results.append({
            "chunk_id": chunk.id,
            "document_id": chunk.document_id,
            "content": chunk.content,
            "similarity": similarity,
            "document_title": document.title if document else "Unknown",
            "source_type": document.source_type if document else "unknown",
            "supplier_id": document.supplier_id if document else None,
        })

    # Sort by similarity descending and return top_k
    results.sort(key=lambda x: x["similarity"], reverse=True)
    return results[:top_k]
