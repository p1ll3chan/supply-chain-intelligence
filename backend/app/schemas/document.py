from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Dict, List, Any, Optional


class DocumentIngest(BaseModel):
    supplier_id: int
    title: str = Field(..., min_length=1, description="Document title must not be empty")
    source_type: str = Field(
        ...,
        description="Document source type",
        pattern="^(news|review|pdf|feedback|other)$",
    )
    content: str = Field(..., min_length=1, description="Document content must not be empty")
    metadata: Optional[Dict[str, Any]] = None


class DocumentResponse(BaseModel):
    id: int
    supplier_id: int
    title: str
    source_type: str
    content: str
    doc_metadata: Optional[Dict[str, Any]] = None
    ingested_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RAGQuery(BaseModel):
    query: str = Field(..., min_length=1, description="Query must not be empty")
    top_k: int = Field(default=5, ge=1, le=20, description="Number of chunks to retrieve")


class IntelligenceReport(BaseModel):
    supplier_id: int
    supplier_name: str
    final_score: Optional[float] = None
    normalized_scores: Optional[Dict[str, float]] = None
    retrieved_chunks_count: int
    report: str
    sources: List[Dict[str, Any]]
    web_sources: Optional[List[Dict[str, Any]]] = None
    # Set when an outside service failed and the report was degraded
    notices: List[str] = []
    # Model that wrote the report, or None for the offline summary built from scores
    generated_by: Optional[str] = None
