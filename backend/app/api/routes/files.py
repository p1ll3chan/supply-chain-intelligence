"""Files kept for the organization (for example the original BOM spreadsheets)."""
from datetime import datetime
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.tenancy import StoredFile
from app.storage import StorageError, read_file

router = APIRouter(prefix="/files", tags=["Files"])


class StoredFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    filename: str
    content_type: str
    size_bytes: int
    purpose: str
    created_at: datetime


@router.get("", response_model=List[StoredFileOut])
def list_files(purpose: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(StoredFile)
    if purpose:
        q = q.filter(StoredFile.purpose == purpose)
    return q.order_by(StoredFile.created_at.desc()).limit(200).all()


@router.get("/{file_id}/download")
def download(file_id: int, db: Session = Depends(get_db)) -> Response:
    row = db.get(StoredFile, file_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found.")
    try:
        data = read_file(db, row)
    except StorageError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e))
    return Response(data, media_type=row.content_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(row.filename)}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    })
