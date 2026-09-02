"""
Event-driven feature updates for Supply Chain ML Models.

Adjusts base ML features based on operational events to trigger
recalibrated predictions.
"""
from typing import Dict, Any

from app.models.supply_chain_event import EventType


def apply_event_to_features(
    base_features: Dict[str, Any],
    event_type: EventType,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Apply event-specific adjustments to base ML features.

    Args:
        base_features: Base features extracted from the purchase order
        event_type: Type of operational event
        payload: Event payload with event-specific data

    Returns:
        Adjusted features dictionary (new dict, base_features is not mutated)
    """
    features = base_features.copy()

    if event_type == EventType.PRODUCTION_PROGRESS_UPDATED:
        _apply_production_progress(features, payload)
    elif event_type == EventType.SUPPLIER_DELAY:
        _apply_supplier_delay(features, payload)
    elif event_type == EventType.QUALITY_FAILURE:
        _apply_quality_failure(features, payload)
    elif event_type == EventType.SHIPMENT_DISPATCHED:
        _apply_shipment_dispatched(features)
    elif event_type == EventType.TRANSIT_DELAY:
        _apply_transit_delay(features, payload)
    elif event_type == EventType.WAREHOUSE_DELAY:
        _apply_warehouse_delay(features, payload)

    return features


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _apply_production_progress(features: Dict[str, Any], payload: Dict[str, Any]) -> None:
    progress_pct = payload["progress_percentage"]
    boost = progress_pct * 0.002
    features["supplier_reliability"] = _clamp(features["supplier_reliability"] + boost, 0.0, 1.0)
    features["historical_on_time_rate"] = features["supplier_reliability"]


def _apply_supplier_delay(features: Dict[str, Any], payload: Dict[str, Any]) -> None:
    delay_days = payload["delay_days"]
    features["supplier_reliability"] = _clamp(features["supplier_reliability"] - delay_days * 0.02, 0.0, 1.0)
    features["historical_delay_rate"] = 1.0 - features["supplier_reliability"]


def _apply_quality_failure(features: Dict[str, Any], payload: Dict[str, Any]) -> None:
    rejected_qty = payload["rejected_quantity"]
    features["quality_score"] = _clamp(features["quality_score"] - rejected_qty * 0.05, 0.0, 10.0)


def _apply_shipment_dispatched(features: Dict[str, Any]) -> None:
    features["supplier_reliability"] = _clamp(features["supplier_reliability"] + 0.05, 0.0, 1.0)
    features["historical_on_time_rate"] = features["supplier_reliability"]


def _apply_transit_delay(features: Dict[str, Any], payload: Dict[str, Any]) -> None:
    delay_days = payload["delay_days"]
    features["supplier_reliability"] = _clamp(features["supplier_reliability"] - delay_days * 0.015, 0.0, 1.0)
    features["historical_delay_rate"] = 1.0 - features["supplier_reliability"]


def _apply_warehouse_delay(features: Dict[str, Any], payload: Dict[str, Any]) -> None:
    delay_days = payload["delay_days"]
    features["capacity_flexibility"] = _clamp(features["capacity_flexibility"] - delay_days * 0.03, 0.0, 10.0)
