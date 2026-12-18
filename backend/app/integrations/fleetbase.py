"""
Fleetbase API client and webhook signature check.

Fleetbase (https://github.com/fleetbase/fleetbase) is an open-source logistics platform.
We talk to its public REST API only, so this code has no AGPL dependency on Fleetbase:

- POST /v1/orders            create a delivery order (pickup -> dropoff)
- GET  /v1/orders/{id}       read an order's status and assigned driver

Fleetbase signs webhooks to a registered endpoint with the header
``X-Fleetbase-Signature: t=<unix>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">`` using the
endpoint's signing secret, and rejects deliveries older than five minutes on its side too.
"""
import hashlib
import hmac
import time
from typing import Any, Dict, Optional, Tuple

import httpx

from app.core.config import get_settings

SIGNATURE_HEADER = "X-Fleetbase-Signature"

# Fleetbase's failed-delivery vocabulary (DeliveryAttempts::REASONS / OUTCOMES). Only outcomes
# that keep the goods with the driver or depot are offered: "neighbour" and "safe_place" count
# as delivered in Fleetbase, which would be wrong for a factory delivery.
FAIL_REASONS = {
    "not_home": "Nobody to receive it", "refused": "Refused", "damaged": "Damaged",
    "wrong_address": "Wrong address", "no_access": "Can't get in", "unsafe": "Unsafe", "other": "Other",
}
FAIL_OUTCOMES = {"try_later": "Try again later today", "depot": "Back to the depot", "reschedule": "Reschedule"}
SIGNATURE_TOLERANCE_SECONDS = 300


class FleetbaseError(Exception):
    """A Fleetbase API call failed. `status_code` is None when Fleetbase was unreachable."""

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


class FleetbaseClient:
    def __init__(self, base_url: str, api_key: str, timeout: float = 15.0,
                 transport: Optional[httpx.BaseTransport] = None):
        if not base_url or not api_key:
            raise FleetbaseError("Fleetbase is not configured: set FLEETBASE_API_URL and FLEETBASE_API_KEY.")
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=timeout,
            transport=transport,
        )

    def _request(self, method: str, path: str, **kwargs) -> Any:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as e:
            raise FleetbaseError(f"Could not reach Fleetbase: {e.__class__.__name__}") from e
        if response.status_code >= 400:
            raise FleetbaseError(_error_message(response), status_code=response.status_code)
        try:
            return response.json()
        except ValueError as e:
            raise FleetbaseError("Fleetbase returned a non-JSON response.", response.status_code) from e

    def create_order(self, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._request("POST", "/v1/orders", json=body)

    def get_order(self, order_id: str) -> Dict[str, Any]:
        return self._request("GET", f"/v1/orders/{order_id}")

    def assign_driver(self, order_id: str, driver_id: str) -> Dict[str, Any]:
        return self._request("PUT", f"/v1/orders/{order_id}", json={"driver": driver_id})

    def dispatch_order(self, order_id: str) -> Dict[str, Any]:
        return self._request("POST", f"/v1/orders/{order_id}/dispatch")

    def complete_order(self, order_id: str) -> Dict[str, Any]:
        return self._request("POST", f"/v1/orders/{order_id}/complete")

    def fail_order(self, order_id: str, reason: str, outcome: str) -> Dict[str, Any]:
        return self._request("POST", f"/v1/orders/{order_id}/fail", json={"reason": reason, "outcome": outcome})

    def list_drivers(self, limit: int = 100) -> list:
        body = self._request("GET", "/v1/drivers", params={"limit": limit})
        # Fleetbase returns a bare list, or {"data": [...]} when paginated
        return body if isinstance(body, list) else body.get("data") or body.get("drivers") or []

    def create_driver(self, name: str, phone: Optional[str] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"name": name}
        if phone:
            payload["phone"] = phone
        return self._request("POST", "/v1/drivers", json=payload)

    def close(self) -> None:
        self._http.close()


def _error_message(response: httpx.Response) -> str:
    """Fleetbase errors look like {"errors": ["..."]} or {"error": "..."}; keep it short."""
    try:
        body = response.json()
    except ValueError:
        return f"Fleetbase returned HTTP {response.status_code}."
    errors = body.get("errors") if isinstance(body, dict) else None
    if isinstance(errors, list) and errors:
        return f"Fleetbase: {'; '.join(str(e) for e in errors[:3])}"
    if isinstance(errors, dict) and errors:
        return "Fleetbase: " + "; ".join(f"{k}: {v}" for k, v in list(errors.items())[:3])
    if isinstance(body, dict) and body.get("error"):
        return f"Fleetbase: {body['error']}"
    return f"Fleetbase returned HTTP {response.status_code}."


def get_client() -> FleetbaseClient:
    s = get_settings()
    return FleetbaseClient(s.FLEETBASE_API_URL, s.FLEETBASE_API_KEY, s.FLEETBASE_TIMEOUT_SECONDS)


def is_configured() -> bool:
    s = get_settings()
    return bool(s.FLEETBASE_API_URL and s.FLEETBASE_API_KEY)


def verify_signature(raw_body: bytes, header: Optional[str], secret: str,
                     now: Optional[int] = None, tolerance: int = SIGNATURE_TOLERANCE_SECONDS) -> bool:
    """Check a Fleetbase webhook signature header against the exact raw request body."""
    if not header or not secret:
        return False
    timestamp, signatures = _parse_signature_header(header)
    if timestamp is None or not signatures:
        return False
    if abs((now if now is not None else int(time.time())) - timestamp) > tolerance:
        return False
    signed = str(timestamp).encode() + b"." + raw_body
    expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, sig) for sig in signatures)


def _parse_signature_header(header: str) -> Tuple[Optional[int], list]:
    timestamp, signatures = None, []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t" and value.isdigit():
            timestamp = int(value)
        elif key == "v1" and value:
            signatures.append(value)
    return timestamp, signatures


def sign(raw_body: bytes, secret: str, timestamp: Optional[int] = None) -> str:
    """Build a signature header the way Fleetbase does (used by tests and local replays)."""
    ts = timestamp if timestamp is not None else int(time.time())
    digest = hmac.new(secret.encode(), str(ts).encode() + b"." + raw_body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


def point_from(value: Any) -> Optional[Tuple[float, float]]:
    """(latitude, longitude) from the location shapes Fleetbase serializes, or None.

    Accepts GeoJSON {"type": "Point", "coordinates": [lng, lat]}, {"latitude", "longitude"},
    {"lat", "lng"} and [lat, lng]. Fleetbase uses (0, 0) for "no location yet", so that is None.
    """
    lat = lng = None
    if isinstance(value, dict):
        coords = value.get("coordinates")
        if isinstance(coords, (list, tuple)) and len(coords) >= 2:
            lng, lat = coords[0], coords[1]
        elif "latitude" in value and "longitude" in value:
            lat, lng = value["latitude"], value["longitude"]
        elif "lat" in value and ("lng" in value or "lon" in value):
            lat, lng = value["lat"], value.get("lng", value.get("lon"))
    elif isinstance(value, (list, tuple)) and len(value) >= 2:
        lat, lng = value[0], value[1]
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    if (lat, lng) == (0.0, 0.0) or not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None
    return lat, lng
