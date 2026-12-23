"""Refuse to run staging or production with settings that are only safe on a laptop.

Called when the API and the worker start. Development and testing are not checked.
Errors stop the process; warnings are logged and the process starts.
"""
from __future__ import annotations

import logging
from typing import List, Tuple
from urllib.parse import urlparse

from app.core.config import Settings

logger = logging.getLogger(__name__)

CHECKED_ENVS = {"staging", "production"}
DEV_PASSWORDS = {"scis_password", "postgres", "password", "changeme"}


class UnsafeConfiguration(SystemExit):
    pass


def problems(s: Settings) -> Tuple[List[str], List[str]]:
    env = s.APP_ENV.lower()
    errors: List[str] = []
    warnings: List[str] = []
    if env not in CHECKED_ENVS:
        return errors, warnings
    prod = env == "production"

    db = urlparse(s.DATABASE_URL)
    if db.scheme.startswith("sqlite"):
        errors.append("DATABASE_URL is SQLite. Use PostgreSQL: row-level security only exists there.")
    elif (db.password or "") in DEV_PASSWORDS or not db.password:
        errors.append("DATABASE_URL uses an empty or well-known password.")
    if db.username in ("postgres",):
        errors.append("DATABASE_URL connects as the 'postgres' superuser, which bypasses row-level "
                      "security. Connect as the application role (see docs/DEPLOYMENT.md).")

    app_url = urlparse(s.PUBLIC_APP_URL)
    if app_url.hostname in (None, "localhost", "127.0.0.1"):
        (errors if prod else warnings).append(
            "PUBLIC_APP_URL points at localhost; links in emails won't work for anyone else.")
    elif app_url.scheme != "https":
        (errors if prod else warnings).append("PUBLIC_APP_URL is not https.")
    if s.COOKIE_SECURE is False:
        (errors if prod else warnings).append("COOKIE_SECURE=false sends session cookies over plain http.")

    if s.BILLING_PROVIDER == "stripe" and not s.STRIPE_WEBHOOK_SECRET:
        errors.append("BILLING_PROVIDER=stripe needs STRIPE_WEBHOOK_SECRET, or plan changes are never applied.")
    if s.BILLING_PROVIDER == "razorpay" and not s.RAZORPAY_WEBHOOK_SECRET:
        errors.append("BILLING_PROVIDER=razorpay needs RAZORPAY_WEBHOOK_SECRET, or plan changes are never applied.")
    if s.BILLING_PROVIDER not in ("", "stripe", "razorpay"):
        errors.append(f"Unknown BILLING_PROVIDER {s.BILLING_PROVIDER!r}.")

    if s.STORAGE_BACKEND == "s3" and not s.S3_BUCKET:
        errors.append("STORAGE_BACKEND=s3 needs S3_BUCKET.")
    elif s.STORAGE_BACKEND == "local":
        warnings.append("Files are stored on local disk; use STORAGE_BACKEND=s3 when running more than one server.")
    if s.EMAIL_BACKEND == "log":
        warnings.append("EMAIL_BACKEND=log: verification, reset and invitation emails are only written to the log.")
    if not s.REDIS_URL:
        warnings.append("REDIS_URL is empty: sign-in rate limits are per process.")
    if not s.METRICS_TOKEN:
        warnings.append("METRICS_TOKEN is empty: /api/v1/metrics is open to anyone who can reach the API.")
    if "*" in s.cors_origins:
        errors.append("CORS_ORIGINS must not contain '*' (sessions use cookies).")
    return errors, warnings


def check(s: Settings) -> None:
    errors, warnings = problems(s)
    for w in warnings:
        logger.warning("configuration: %s", w)
    if errors:
        for e in errors:
            logger.error("configuration: %s", e)
        raise UnsafeConfiguration(
            f"Refusing to start with APP_ENV={s.APP_ENV}: " + " ".join(errors))
