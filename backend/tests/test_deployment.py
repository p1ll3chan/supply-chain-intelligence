"""Staging and production refuse to start with settings that are only safe locally."""
import pytest

from app.core import deployment
from app.core.config import Settings

SAFE = dict(
    APP_ENV="production",
    DATABASE_URL="postgresql://sci_app:Long-Random-Secret-1@db:5432/sci",
    PUBLIC_APP_URL="https://app.example.com",
    STORAGE_BACKEND="s3", S3_BUCKET="sci-files",
    EMAIL_BACKEND="smtp", REDIS_URL="redis://redis:6379/0", METRICS_TOKEN="t" * 32,
    CORS_ORIGINS="",
)


def settings(**over):
    return Settings(_env_file=None, **{**SAFE, **over})


def test_a_safe_production_configuration_passes():
    assert deployment.problems(settings()) == ([], [])
    deployment.check(settings())


def test_development_and_testing_are_not_checked():
    for env in ("development", "testing"):
        assert deployment.problems(settings(APP_ENV=env, DATABASE_URL="sqlite:///./x.db")) == ([], [])


@pytest.mark.parametrize("over, fragment", [
    ({"DATABASE_URL": "sqlite:///./prod.db"}, "SQLite"),
    ({"DATABASE_URL": "postgresql://scis_user:scis_password@db/scis"}, "well-known password"),
    ({"DATABASE_URL": "postgresql://sci_app@db/sci"}, "empty or well-known password"),
    ({"DATABASE_URL": "postgresql://postgres:Long-Random-Secret-1@db/sci"}, "superuser"),
    ({"PUBLIC_APP_URL": "http://localhost:3000"}, "localhost"),
    ({"PUBLIC_APP_URL": "http://app.example.com"}, "not https"),
    ({"COOKIE_SECURE": False}, "COOKIE_SECURE"),
    ({"BILLING_PROVIDER": "stripe", "STRIPE_SECRET_KEY": "sk_test_x"}, "STRIPE_WEBHOOK_SECRET"),
    ({"BILLING_PROVIDER": "razorpay"}, "RAZORPAY_WEBHOOK_SECRET"),
    ({"BILLING_PROVIDER": "paypal"}, "Unknown BILLING_PROVIDER"),
    ({"S3_BUCKET": ""}, "S3_BUCKET"),
    ({"CORS_ORIGINS": "*"}, "CORS_ORIGINS"),
])
def test_unsafe_production_settings_stop_the_process(over, fragment):
    with pytest.raises(deployment.UnsafeConfiguration) as e:
        deployment.check(settings(**over))
    assert fragment in str(e.value)


def test_staging_only_warns_about_public_url_and_cookies():
    errors, warnings = deployment.problems(settings(
        APP_ENV="staging", PUBLIC_APP_URL="http://localhost:3000", COOKIE_SECURE=False))
    assert errors == []
    assert any("localhost" in w for w in warnings) and any("COOKIE_SECURE" in w for w in warnings)


def test_missing_services_are_warnings():
    _, warnings = deployment.problems(settings(
        STORAGE_BACKEND="local", EMAIL_BACKEND="log", REDIS_URL="", METRICS_TOKEN=""))
    assert len(warnings) == 4


def test_cors_origins_come_from_settings():
    assert settings(CORS_ORIGINS="https://a.example, https://b.example").cors_origins == [
        "https://a.example", "https://b.example"]
