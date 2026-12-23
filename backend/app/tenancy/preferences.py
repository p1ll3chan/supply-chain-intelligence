"""Per-organization preferences (stored in organizations.settings["preferences"]).

Validated here, so a bad value can never reach the code that uses it, and read with
`of(db)`: the preferences of the organization the session is scoped to (requests and jobs
alike), cached on the session. Missing keys fall back to the defaults below, so older
organizations need no data migration.
"""
from __future__ import annotations

from typing import Dict, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.config import get_settings

SCORING_METRICS = ("price", "lead_time_days", "quality_score", "financial_stability_score",
                   "sustainability_score", "capacity_flexibility_score", "moq", "payment_terms")
DEFAULT_WEIGHTS = {"price": 30.0, "lead_time_days": 20.0, "quality_score": 25.0,
                   "financial_stability_score": 15.0, "moq": 10.0}


class RiskPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # A delivery is flagged "watch" when its predicted delay probability reaches this
    watch_delay_probability: float = Field(0.6, ge=0.05, le=0.99)
    # Lateness (days past the required date) tolerated before a delivery needs action
    act_after_delay_days: float = Field(0.0, ge=0, le=60)


class AIPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True                      # off: AI features use their offline fallbacks
    report_model: Optional[str] = None        # None: the platform default
    agent_model: Optional[str] = None

    @field_validator("report_model", "agent_model")
    @classmethod
    def _allowed(cls, v: Optional[str]) -> Optional[str]:
        if v in (None, ""):
            return None
        allowed = allowed_models()
        if v not in allowed:
            raise ValueError(f"Model not offered on this platform. Choose one of: {', '.join(sorted(allowed))}")
        return v


class ProcurementPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default_payment_days: int = Field(45, ge=0, le=365)
    # Purchase orders always need a person's approval; there is no switch to turn that off.


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scoring_weights: Dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    risk: RiskPreferences = Field(default_factory=RiskPreferences)
    ai: AIPreferences = Field(default_factory=AIPreferences)
    procurement: ProcurementPreferences = Field(default_factory=ProcurementPreferences)

    @model_validator(mode="after")
    def _weights(self):
        unknown = set(self.scoring_weights) - set(SCORING_METRICS)
        if unknown:
            raise ValueError(f"Unknown scoring metric(s): {', '.join(sorted(unknown))}")
        if any(w < 0 for w in self.scoring_weights.values()):
            raise ValueError("Scoring weights can't be negative.")
        if abs(sum(self.scoring_weights.values()) - 100.0) > 0.01:
            raise ValueError("Scoring weights must add up to 100.")
        return self


def allowed_models() -> set:
    s = get_settings()
    configured = {m.strip() for m in s.AI_ALLOWED_MODELS.split(",") if m.strip()}
    return configured | {s.OPENROUTER_REPORT_MODEL, s.OPENROUTER_AGENT_MODEL}


def parse(settings: Optional[dict]) -> Preferences:
    """Preferences from an organization's settings JSON. Values that no longer validate (for
    example a model the platform stopped offering) fall back to the default for that section."""
    raw = (settings or {}).get("preferences") or {}
    try:
        return Preferences.model_validate(raw)
    except ValueError:
        good = {}
        for key in ("scoring_weights", "risk", "ai", "procurement"):
            if key in raw:
                try:
                    Preferences.model_validate({key: raw[key]})
                    good[key] = raw[key]
                except ValueError:
                    pass
        return Preferences.model_validate(good)


def for_org(db, organization_id: int) -> Preferences:
    from app.models.tenancy import Organization
    settings = db.query(Organization.settings).filter(Organization.id == organization_id).scalar()
    return parse(settings)


def of(db) -> Preferences:
    """Preferences of the organization this session is scoped to; defaults if none."""
    from app.tenancy import get_tenant
    org = get_tenant(db)
    if org is None:
        return Preferences()
    cache = db.info.setdefault("_preferences", {})
    if org not in cache:
        cache[org] = for_org(db, org)
    return cache[org]


def forget(db) -> None:
    """Drop cached preferences (after they are changed in this session)."""
    db.info.pop("_preferences", None)
