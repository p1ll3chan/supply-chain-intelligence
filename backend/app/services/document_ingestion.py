from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session

from app.models.document import Document, DocumentChunk
from app.models.supplier import Supplier


def ingest_document(
    db: Session,
    supplier_id: int,
    title: str,
    source_type: str,
    content: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> Document:
    """
    Ingest a document into the system.
    Creates the document record and chunks it for vector storage.
    """
    supplier = db.query(Supplier).filter(Supplier.id == supplier_id).first()
    if not supplier:
        raise ValueError(f"Supplier with ID {supplier_id} not found.")

    document = Document(
        supplier_id=supplier_id,
        title=title,
        source_type=source_type,
        content=content,
        doc_metadata=metadata,
    )
    db.add(document)
    db.flush()

    # Chunk the document
    chunks = chunk_text(content)
    for idx, chunk_content in enumerate(chunks):
        chunk = DocumentChunk(
            document_id=document.id,
            chunk_index=idx,
            content=chunk_content,
        )
        db.add(chunk)

    db.commit()
    db.refresh(document)
    return document


def chunk_text(text: str, chunk_size: int = 500, overlap: int = 50) -> List[str]:
    """
    Split text into overlapping chunks for embedding.
    """
    if not text:
        return []

    chunks = []
    start = 0
    text_len = len(text)

    while start < text_len:
        end = start + chunk_size
        chunk = text[start:end]
        if chunk.strip():
            chunks.append(chunk)
        start = end - overlap
        if start + chunk_size >= text_len:
            break

    if not chunks:
        chunks = [text]

    return chunks


def get_documents_for_supplier(
    db: Session,
    supplier_id: int,
) -> List[Document]:
    """
    Retrieve all documents for a given supplier.
    """
    return db.query(Document).filter(Document.supplier_id == supplier_id).all()


def get_chunks_for_document(
    db: Session,
    document_id: int,
) -> List[DocumentChunk]:
    """
    Retrieve all chunks for a given document.
    """
    return (
        db.query(DocumentChunk)
        .filter(DocumentChunk.document_id == document_id)
        .order_by(DocumentChunk.chunk_index)
        .all()
    )
