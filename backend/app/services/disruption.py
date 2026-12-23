"""
Disruption decision engine: when a delivery is in trouble, what can the buyer do?

Combines the ML prediction, live tracking ETA and inventory position into the expected
delay and the stock impact, then costs out the recovery options and ranks them.
All money figures are rough planning estimates in the PO's currency, not quotes.
"""
import math
from decimal import Decimal
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.inventory import InventoryProfile
from app.core.money import to_decimal
from app.tenancy import preferences
from app.models.purchase_order import PurchaseOrder, POStatus
from app.models.shipment import Shipment, ShipmentStatus, TransportMode
from app.models.supply_chain_event import PredictionHistory
from app.models.supplier import SupplierComponent
from app.services.recommendation import _best_listing, _latest_quote
from app.services.tracking import KM_PER_DAY, tracking_summary

EXPRESS_ROAD_PREMIUM = Decimal("0.04")      # share of PO value
AIR_FREIGHT_PREMIUM = Decimal("0.15")
EMERGENCY_BUY_PREMIUM = Decimal("0.10")     # spot-buy markup on top of the alternate supplier's price


def _utc(dt):
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def assess_disruption(db: Session, po_id: int, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    if not po:
        raise ValueError(f"Purchase order {po_id} not found.")
    if po.status in (POStatus.DELIVERED, POStatus.CANCELLED):
        raise ValueError(f"Purchase order {po_id} is {po.status.value}; nothing to recover.")

    required = _utc(po.required_inventory_date)
    shipment = db.query(Shipment).filter(Shipment.purchase_order_id == po_id).first()
    tracking = tracking_summary(db, shipment, now) if shipment else None
    prediction = (db.query(PredictionHistory).filter(PredictionHistory.purchase_order_id == po_id)
                  .order_by(PredictionHistory.created_at.desc(), PredictionHistory.id.desc()).first())

    # Expected arrival: live tracking beats the model once the goods are moving
    if tracking and tracking["eta"]:
        expected, basis = datetime.fromisoformat(tracking["eta"]), "live_tracking"
        # A stalled vehicle's ETA assumes it moves again now; don't let it hide a predicted delay
        if tracking["status"] == ShipmentStatus.STALLED.value and prediction:
            predicted = _utc(prediction.predicted_arrival_date)
            if predicted > expected:
                expected, basis = predicted, "ml_prediction (vehicle stalled)"
    elif prediction:
        expected, basis = _utc(prediction.predicted_arrival_date), "ml_prediction"
    elif po.promised_delivery_date:
        expected, basis = _utc(po.promised_delivery_date), "supplier_promise"
    else:
        expected, basis = required, "required_date"
    delay_days = max(0.0, (expected - required).total_seconds() / 86400)
    delay_probability = prediction.delay_probability if prediction else None

    profile = db.query(InventoryProfile).filter(InventoryProfile.component_id == po.component_id).first()
    days_to_arrival = max(0.0, (expected - now).total_seconds() / 86400)
    stock = None
    if profile:
        available = profile.current_stock - profile.reserved_stock
        cover_days = available / profile.daily_consumption if profile.daily_consumption > 0 else math.inf
        usable_safety_days = (profile.safety_stock / profile.daily_consumption
                              if profile.daily_consumption > 0 else math.inf)
        shortfall_days = max(0.0, days_to_arrival - cover_days)
        stock = {
            "available_stock": available,
            "daily_consumption": profile.daily_consumption,
            "stock_cover_days": None if math.isinf(cover_days) else round(cover_days, 1),
            "safety_stock_days": None if math.isinf(usable_safety_days) else round(usable_safety_days, 1),
            "shortfall_days": round(shortfall_days, 1),
            "units_short": round(shortfall_days * profile.daily_consumption, 1),
        }

    stalled = bool(tracking and tracking["status"] == ShipmentStatus.STALLED.value)
    severity = _severity(delay_days, delay_probability, stock, stalled, preferences.of(db).risk)
    options = _options(db, po, shipment, tracking, delay_days, stock, now) if severity != "none" else []
    return {
        "purchase_order_id": po.id,
        "po_number": po.po_number,
        "severity": severity,
        "expected_arrival": expected.isoformat(),
        "expected_arrival_basis": basis,
        "required_inventory_date": required.isoformat(),
        "expected_delay_days": round(delay_days, 1),
        "delay_probability": delay_probability,
        "stock_position": stock,
        "tracking": ({k: tracking[k] for k in ("status", "remaining_distance_km", "eta", "slack_days")}
                     if tracking else None),
        "options": options,
        "recommended_option": next((o["action"] for o in options if o["recommended"]), None),
    }


def _severity(delay_days, delay_probability, stock, stalled=False, risk=None) -> str:
    """critical: production will run short; act: late beyond the organization's tolerance;
    watch: stalled, slightly late, or likely to be late (its probability threshold)."""
    risk = risk or preferences.RiskPreferences()
    if stock and stock["units_short"] > 0:
        return "critical"
    if delay_days > risk.act_after_delay_days:
        return "act"
    if stalled or delay_days > 0:
        return "watch"
    if delay_probability is not None and delay_probability >= risk.watch_delay_probability:
        return "watch"
    return "none"


# How disruptive each lever is to run, independent of money: low < medium < high
EFFORT = {"WAIT_AND_MONITOR": "low", "DRAW_SAFETY_STOCK": "low", "ESCALATE_TO_SUPPLIER": "low",
          "EXPEDITE_EXPRESS_ROAD": "medium", "EXPEDITE_AIR": "medium", "SPLIT_ORDER_EMERGENCY_BUY": "medium",
          "RESCHEDULE_PRODUCTION": "medium", "SWITCH_SUPPLIER": "high"}
EFFORT_RANK = {"low": 0, "medium": 1, "high": 2}


def _option(action, title, detail, recovers_days, cost, feasible=True, needs=None) -> Dict[str, Any]:
    return {"action": action, "title": title, "detail": detail, "feasible": feasible,
            "recovers_days": round(recovers_days, 1),
            # estimated in the PO's currency, computed in Decimal
            "estimated_extra_cost": float(round(to_decimal(cost), 2)),
            "effort": EFFORT[action], "requires_approval_from": needs or "procurement manager",
            "recommended": False}


def _options(db, po, shipment, tracking, delay_days, stock, now) -> List[Dict[str, Any]]:
    opts: List[Dict[str, Any]] = []
    # The gap that matters: days production would be short of material if we know stock,
    # otherwise lateness against the required date.
    gap = stock["shortfall_days"] if stock else delay_days

    # 1. Absorb with stock on hand
    if stock:
        safety = stock["safety_stock_days"] or 0.0
        if stock["shortfall_days"] == 0:
            opts.append(_option("WAIT_AND_MONITOR", "Wait and monitor",
                                f"Current stock covers {stock['stock_cover_days']} days, beyond the expected arrival.",
                                gap, 0.0))
        elif safety >= stock["shortfall_days"]:
            opts.append(_option("DRAW_SAFETY_STOCK", "Draw down safety stock",
                                f"Safety stock covers {safety:.1f} days against a {stock['shortfall_days']:.1f}-day gap. "
                                "Replenish it on arrival.", stock["shortfall_days"], 0.0,
                                needs="plant / inventory manager"))

    # 2. Speed up the current shipment
    remaining_km = tracking["remaining_distance_km"] if tracking else None
    not_arrived = not shipment or shipment.status != ShipmentStatus.ARRIVED
    if not_arrived and remaining_km and shipment and shipment.mode == TransportMode.ROAD:
        normal_days = remaining_km / KM_PER_DAY[TransportMode.ROAD]
        express_days = remaining_km / 600.0   # team drivers, non-stop
        opts.append(_option("EXPEDITE_EXPRESS_ROAD", "Switch to express / team-driver road freight",
                            f"{remaining_km:.0f} km left: about {express_days:.1f} days instead of {normal_days:.1f}.",
                            max(0.0, normal_days - express_days), po.total_value * EXPRESS_ROAD_PREMIUM))
    if not_arrived and (shipment is None or shipment.status in (ShipmentStatus.PENDING, ShipmentStatus.STALLED)):
        dist = remaining_km if remaining_km else 1000.0
        road_days = dist / KM_PER_DAY[TransportMode.ROAD]
        air_days = 1.5   # pickup + flight + last mile
        if road_days > air_days:
            opts.append(_option("EXPEDITE_AIR", "Move the consignment by air freight",
                                f"Roughly {air_days} days door to door vs {road_days:.1f} by road. Check weight/volume first.",
                                road_days - air_days, po.total_value * AIR_FREIGHT_PREMIUM))

    # 3. Alternate supplier for the gap (split) or the whole order
    alt = _best_alternate(db, po)
    if alt:
        alt_lead = alt["lead_time_days"]
        if stock and stock["stock_cover_days"] is not None:
            # an alternate lot helps for the part of the shortfall after it lands
            recovers = max(0.0, gap - max(0.0, alt_lead - stock["stock_cover_days"]))
        else:
            days_to_required = max(0.0, (_utc(po.required_inventory_date) - now).total_seconds() / 86400)
            recovers = max(0.0, delay_days - max(0.0, alt_lead - days_to_required))
        gap_units = stock["units_short"] if stock and stock["units_short"] > 0 else None
        if gap_units:
            cost = to_decimal(gap_units) * (alt["unit_price"] or po.unit_price) * (1 + EMERGENCY_BUY_PREMIUM)
            opts.append(_option("SPLIT_ORDER_EMERGENCY_BUY", f"Emergency buy of {gap_units:.0f} units from {alt['supplier_name']}",
                                f"Cover only the shortfall; keep the main order. Their lead time is ~{alt_lead:.0f} days "
                                f"({alt['basis']}).", recovers, cost))
        dispatched = shipment is not None and shipment.status != ShipmentStatus.PENDING
        extra = (((alt["unit_price"] or po.unit_price) - po.unit_price) * to_decimal(po.quantity))
        price_note = (f" Their unit price is {abs(extra) / to_decimal(po.quantity):,.2f} {po.currency} lower, "
                      "before any cancellation charges."
                      if extra < 0 else "")
        if not dispatched:   # goods already on the road can't be re-sourced
            opts.append(_option("SWITCH_SUPPLIER", f"Re-source the full order from {alt['supplier_name']}",
                                f"Cancel or reduce PO {po.po_number} (check the cancellation terms in the "
                                f"agreement). Lead time ~{alt_lead:.0f} days ({alt['basis']}).{price_note}",
                                recovers, max(0.0, extra), needs="procurement head"))

    # 4. Production-side and supplier-side levers
    if gap > 0:
        opts.append(_option("RESCHEDULE_PRODUCTION", "Re-sequence production",
                            f"Pull forward jobs that don't use this material for ~{math.ceil(gap)} days.",
                            gap, 0.0, needs="production planning"))
        opts.append(_option("ESCALATE_TO_SUPPLIER", "Escalate with the supplier",
                            "Ask for a firm recovery date, partial dispatch of ready stock, and invoke the "
                            "late-delivery clause. The agent can draft this message.", min(gap, 2.0), 0.0))

    _mark_recommended(opts, gap)
    order = {o["action"]: i for i, o in enumerate(opts)}
    opts.sort(key=lambda o: (not o["recommended"], not o["feasible"], -min(o["recovers_days"], gap),
                             o["estimated_extra_cost"], order[o["action"]]))
    return opts


# Levers whose recovery is a judgement call rather than a supply fix; used only as a fallback
FALLBACK_ACTIONS = {"RESCHEDULE_PRODUCTION", "ESCALATE_TO_SUPPLIER"}


def _mark_recommended(opts, gap) -> None:
    """
    Cheapest feasible supply-side option that closes the whole gap; else the supply-side option
    that closes most of it; else re-sequencing production.
    """
    supply = [o for o in opts if o["feasible"] and o["action"] not in FALLBACK_ACTIONS]
    closing = [o for o in supply if o["recovers_days"] >= gap]
    if closing:
        # least disruptive first, then cheapest
        pick = min(closing, key=lambda o: (EFFORT_RANK[o["effort"]], o["estimated_extra_cost"]))
    elif any(o["recovers_days"] > 0 for o in supply):
        pick = max(supply, key=lambda o: (o["recovers_days"], -o["estimated_extra_cost"]))
    else:
        pick = next((o for o in opts if o["action"] == "RESCHEDULE_PRODUCTION"), None)
    if pick:
        pick["recommended"] = True


def _best_alternate(db: Session, po: PurchaseOrder) -> Optional[Dict[str, Any]]:
    links = (db.query(SupplierComponent)
             .filter(SupplierComponent.component_id == po.component_id, SupplierComponent.supplier_id != po.supplier_id)
             .order_by(SupplierComponent.confidence_score.desc()).all())
    best = None
    for link in links:
        quote = _latest_quote(db, link.supplier_id, po.component_id)
        if quote:
            # prices in another currency can't be compared without a rate: leave the price out
            cand = {"lead_time_days": float(quote.lead_time_days),
                    "unit_price": quote.price if quote.currency == po.currency else None, "basis": "quoted"}
        else:
            listing = _best_listing(db, link.supplier_id, po.component)
            if not listing:
                continue
            cand = {"lead_time_days": 10.0, "unit_price": listing.price if listing.currency == po.currency else None,
                    "basis": "estimated from listing"}
        cand.update(supplier_id=link.supplier_id, supplier_name=link.supplier.supplier_name)
        if best is None or (cand["lead_time_days"], cand["unit_price"] or math.inf) < \
                (best["lead_time_days"], best["unit_price"] or math.inf):
            best = cand
    return best
