"""Request and response models for accounts, sessions, organizations and members."""
import re
from datetime import datetime
from typing import List, Optional
from zoneinfo import available_timezones

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.auth.tokens import UTCDateTime
from app.models.tenancy import Role

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
_TIMEZONES = available_timezones()


def _email(v: str) -> str:
    v = v.strip().lower()
    if len(v) > 320 or not _EMAIL.match(v):
        raise ValueError("Enter a valid email address.")
    return v


class EmailIn(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: str) -> str:
        return _email(v)


class RegisterIn(EmailIn):
    password: str = Field(min_length=1, max_length=256)
    full_name: Optional[str] = Field(default=None, max_length=200)


class LoginIn(EmailIn):
    password: str = Field(min_length=1, max_length=256)


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class ResetPasswordIn(TokenIn):
    new_password: str = Field(min_length=1, max_length=256)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class PasswordConfirmIn(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class ProfileUpdateIn(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=200)


class MessageOut(BaseModel):
    message: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    full_name: Optional[str]
    email_verified: bool
    created_at: datetime


class MembershipOut(BaseModel):
    organization_id: int
    organization_name: str
    organization_slug: str
    role: str
    organization_status: str


class MeOut(BaseModel):
    user: UserOut
    memberships: List[MembershipOut]
    active_organization_id: Optional[int]


class LoginOut(MeOut):
    csrf_token: str


class SessionOut(BaseModel):
    id: int
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    ip_address: Optional[str]
    user_agent: Optional[str]
    current: bool


class ActiveOrganizationIn(BaseModel):
    organization_id: int


# --- Organizations ---------------------------------------------------------------------------

class _OrgFields(BaseModel):
    country: Optional[str] = Field(default=None, description="ISO 3166-1 alpha-2, e.g. IN")
    default_currency: Optional[str] = Field(default=None, description="ISO 4217, e.g. INR")
    timezone: Optional[str] = Field(default=None, description="IANA, e.g. Asia/Kolkata")
    measurement_system: Optional[str] = Field(default=None, description="metric or imperial")
    tax_jurisdiction: Optional[str] = Field(default=None, max_length=40)

    @field_validator("country")
    @classmethod
    def _country(cls, v):
        if v is None:
            return v
        v = v.strip().upper()
        from app.core.countries import COUNTRIES
        if v not in COUNTRIES:
            raise ValueError("Use a two-letter ISO 3166 country code, e.g. IN or DE.")
        return v

    @field_validator("default_currency")
    @classmethod
    def _currency(cls, v):
        if v is None:
            return v
        v = v.strip().upper()
        from app.core.money import CURRENCIES
        if v not in CURRENCIES:
            raise ValueError("Use a three-letter ISO 4217 currency code, e.g. INR or EUR.")
        return v

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v):
        if v is not None and v not in _TIMEZONES:
            raise ValueError("Use an IANA time zone, e.g. Asia/Kolkata or Europe/Berlin.")
        return v

    @field_validator("tax_jurisdiction")
    @classmethod
    def _jurisdiction(cls, v):
        """Country, optionally with a subdivision (ISO 3166-2 style): IN, IN-KA, US-CA, DE-BY."""
        if v in (None, ""):
            return None
        v = v.strip().upper()
        from app.core.countries import COUNTRIES
        if not re.fullmatch(r"[A-Z]{2}(-[A-Z0-9]{1,3})?", v) or v[:2] not in COUNTRIES:
            raise ValueError("Use a country code, optionally with a region: IN, IN-KA, US-CA.")
        return v

    @field_validator("measurement_system")
    @classmethod
    def _units(cls, v):
        if v is not None and v not in ("metric", "imperial"):
            raise ValueError("Use metric or imperial.")
        return v


class OrganizationCreateIn(_OrgFields):
    name: str = Field(min_length=2, max_length=200)


class OrganizationUpdateIn(_OrgFields):
    name: Optional[str] = Field(default=None, min_length=2, max_length=200)


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    slug: str
    country: Optional[str]
    default_currency: str
    timezone: str
    measurement_system: str
    tax_jurisdiction: Optional[str]
    plan: str
    status: str
    created_at: datetime
    updated_at: datetime


class CurrentOrganizationOut(OrganizationOut):
    role: str
    permissions: List[str]


def _role(v: str) -> str:
    v = v.strip().upper()
    if v not in Role.ALL:
        raise ValueError(f"Role must be one of: {', '.join(Role.ALL)}.")
    return v


class RoleIn(BaseModel):
    role: str

    @field_validator("role")
    @classmethod
    def _check_role(cls, v: str) -> str:
        return _role(v)


class InvitationIn(EmailIn):
    role: str

    @field_validator("role")
    @classmethod
    def _check_role(cls, v: str) -> str:
        return _role(v)


class MemberOut(BaseModel):
    membership_id: int
    user_id: int
    email: str
    full_name: Optional[str]
    role: str
    joined_at: datetime


class InvitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    role: str
    expires_at: datetime
    created_at: datetime


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    action: str
    actor_user_id: Optional[int]
    entity_type: Optional[str]
    entity_id: Optional[str]
    details: Optional[dict]
    ip_address: Optional[str]
    created_at: UTCDateTime


class InvitationPreviewOut(BaseModel):
    organization_name: str
    role: str
    email: str
    for_you: bool
    expires_at: datetime
