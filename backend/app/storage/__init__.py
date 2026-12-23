"""
Object storage for uploaded and generated files.

STORAGE_BACKEND=local keeps files under STORAGE_LOCAL_PATH (development, one server).
STORAGE_BACKEND=s3 uses any S3-compatible service (AWS S3, Cloudflare R2, Backblaze B2,
SeaweedFS, MinIO...) via S3_* settings.

Every key starts with `org/<organization_id>/`, and files are only ever read through a
tenant-scoped StoredFile row, so one organization cannot reach another's files by guessing a key.
"""
import hashlib
import os
import re
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.tenancy import StoredFile
from app.tenancy import TenantContextMissing, get_tenant


class StorageError(RuntimeError):
    pass


class LocalStorage:
    def __init__(self, root: str) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise StorageError("Key escapes the storage directory.")
        return path

    def put(self, key: str, data: bytes, content_type: str) -> None:  # noqa: ARG002
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, path)            # never leave a half-written file under the real name

    def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError:
            raise StorageError("File is missing from storage.") from None

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def check(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        probe = self.root / f".probe-{uuid.uuid4().hex}"
        probe.write_bytes(b"ok")
        probe.unlink()


class S3Storage:
    def __init__(self, bucket: str, endpoint_url: str, region: str, access_key: str, secret_key: str) -> None:
        import boto3
        from botocore.config import Config
        if not bucket:
            raise StorageError("S3_BUCKET is not set.")
        self.bucket = bucket
        self.client = boto3.client(
            "s3", endpoint_url=endpoint_url or None, region_name=region or None,
            aws_access_key_id=access_key or None, aws_secret_access_key=secret_key or None,
            config=Config(signature_version="s3v4", retries={"max_attempts": 3, "mode": "standard"},
                          s3={"addressing_style": "path" if endpoint_url else "auto"}))

    def put(self, key: str, data: bytes, content_type: str) -> None:
        extra = {} if self._custom_endpoint() else {"ServerSideEncryption": "AES256"}
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type, **extra)

    def get(self, key: str) -> bytes:
        from botocore.exceptions import ClientError
        try:
            return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except ClientError as e:
            raise StorageError(f"Could not read file from storage ({e.response['Error'].get('Code')}).") from None

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def check(self) -> None:
        self.client.head_bucket(Bucket=self.bucket)

    def _custom_endpoint(self) -> bool:
        # AWS encrypts at rest when asked; S3-compatible services differ, so only ask AWS
        return bool(get_settings().S3_ENDPOINT_URL) and "amazonaws.com" not in get_settings().S3_ENDPOINT_URL


@lru_cache
def get_storage():
    s = get_settings()
    if s.STORAGE_BACKEND == "s3":
        return S3Storage(s.S3_BUCKET, s.S3_ENDPOINT_URL, s.S3_REGION, s.S3_ACCESS_KEY_ID, s.S3_SECRET_ACCESS_KEY)
    if s.STORAGE_BACKEND == "local":
        return LocalStorage(s.STORAGE_LOCAL_PATH)
    raise StorageError(f"Unknown STORAGE_BACKEND {s.STORAGE_BACKEND!r} (use local or s3).")


def _safe_name(filename: str) -> str:
    name = os.path.basename(filename or "file").strip() or "file"
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:120]
    return name.lstrip(".") or "file"


def save_file(db: Session, purpose: str, filename: str, data: bytes, content_type: Optional[str] = None,
              user_id: Optional[int] = None) -> StoredFile:
    """Store bytes for the current organization and add the StoredFile row to the session.

    The caller commits. If that commit fails, call discard(row) to remove the stored object.
    """
    org = get_tenant(db)
    if org is None:
        raise TenantContextMissing("Files belong to an organization; set the tenant first.")
    if not re.fullmatch(r"[a-z0-9_]{1,40}", purpose):
        raise ValueError("purpose must be lowercase letters, digits or underscores")
    if len(data) > get_settings().MAX_UPLOAD_MB * 1024 * 1024:
        raise StorageError(f"File is larger than {get_settings().MAX_UPLOAD_MB} MB.")
    key = f"org/{org}/{purpose}/{uuid.uuid4().hex}/{_safe_name(filename)}"
    ctype = content_type or "application/octet-stream"
    get_storage().put(key, data, ctype)
    row = StoredFile(key=key, filename=os.path.basename(filename or "file")[:255], content_type=ctype,
                     size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), purpose=purpose,
                     created_by_user_id=user_id)
    db.add(row)
    return row


def read_file(db: Session, row: StoredFile) -> bytes:
    """Bytes of a file the session's organization owns (the row came from a scoped query)."""
    if not row.key.startswith(f"org/{row.organization_id}/") or row.organization_id != get_tenant(db):
        raise StorageError("File does not belong to this organization.")
    data = get_storage().get(row.key)
    if hashlib.sha256(data).hexdigest() != row.sha256:
        raise StorageError("Stored file failed its integrity check.")
    return data


def discard(row: StoredFile) -> None:
    try:
        get_storage().delete(row.key)
    except Exception:
        pass
