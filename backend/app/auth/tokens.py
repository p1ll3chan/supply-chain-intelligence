"""Random tokens for sessions, CSRF, email verification, password reset and invitations.

Only the SHA-256 hash of a token is ever stored, so a database leak does not leak usable tokens.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timezone
from typing import Annotated

from pydantic import AfterValidator


def new_token() -> str:
    return secrets.token_urlsafe(32)          # 256 bits


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def tokens_match(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a, b)


def as_utc(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes even for timezone-aware columns; they are stored in UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# For response models: a stored timestamp, always sent with its UTC offset
UTCDateTime = Annotated[datetime, AfterValidator(as_utc)]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
