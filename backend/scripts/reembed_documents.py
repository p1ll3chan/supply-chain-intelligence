"""
Re-embed every stored document with the currently configured embedding model.

Run this after changing embedding providers (for example from the offline placeholder to
OpenRouter): vectors from different models have different sizes and cannot be compared,
so document search would find nothing until old chunks are re-embedded.

Usage (from backend/):
    ./venv/bin/python scripts/reembed_documents.py                       # uses DATABASE_URL from .env
    DATABASE_URL=sqlite:///./demo.db ./venv/bin/python scripts/reembed_documents.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app.main  # noqa: E402,F401  (registers all models)
from app.database.session import SessionLocal  # noqa: E402
from app.models.document import Document, DocumentChunk  # noqa: E402
from app.services.embedding import MockEmbeddingProvider, generate_embeddings, get_embedding_provider  # noqa: E402


def main() -> int:
    provider = get_embedding_provider()
    if isinstance(provider, MockEmbeddingProvider):
        print("No embedding model is configured (set OPENROUTER_API_KEY or OPENAI_API_KEY); nothing to do.")
        return 1
    from app.models.tenancy import Organization
    from app.tenancy import tenant_scope
    db = SessionLocal()
    try:
        total_docs = total_chunks = 0
        sizes = set()
        for org in db.query(Organization).order_by(Organization.id).all():
            with tenant_scope(db, org.id):          # each organization's documents, separately
                docs = db.query(Document).all()
                for doc in docs:
                    generate_embeddings(db, provider, doc.id)
                    total_chunks += db.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).count()
                sizes |= {len(c.embedding or []) for c in db.query(DocumentChunk).all()}
                total_docs += len(docs)
        print(f"Re-embedded {total_docs} documents ({total_chunks} chunks) with "
              f"{getattr(provider, '_model', provider)}; vector sizes now: {sorted(sizes) or 'none'}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
