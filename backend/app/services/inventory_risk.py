"""
Inventory Risk Engine.

Calculates inventory and production risks based on current inventory state
and predicted supply arrival dates.
"""
from datetime import datetime, timezone
from typing import Dict, Any


def calculate_inventory_risk(
    current_stock: float,
    reserved_stock: float,
    safety_stock: float,
    daily_consumption: float,
    days_until_arrival: float,
    order_quantity: float,
    required_production_quantity: float,
) -> Dict[str, Any]:
    """
    Calculate inventory and production risk metrics.

    Args:
        current_stock: Current inventory units
        reserved_stock: Units already reserved for other orders
        safety_stock: Minimum stock level that must be maintained
        daily_consumption: Units consumed per day
        days_until_arrival: Days until the PO shipment arrives
        order_quantity: Units ordered in this PO
        required_production_quantity: Units needed for production

    Returns:
        Dictionary with risk metrics
    """
    # Available stock = current - reserved
    available_stock = current_stock - reserved_stock

    # Expected consumption until arrival
    expected_consumption = daily_consumption * days_until_arrival

    # Projected stock at arrival (before PO receipt)
    projected_stock_at_arrival = available_stock - expected_consumption

    # Stockout risk: projected stock goes negative before arrival
    stockout_risk = projected_stock_at_arrival < 0

    # Safety stock violation: projected stock drops below safety stock
    safety_stock_violation = projected_stock_at_arrival < safety_stock

    # Units at risk = how many production units cannot be fulfilled
    # If projected stock is negative, that many units are short
    # Plus any shortfall against required production quantity after arrival
    stock_at_arrival_with_po = projected_stock_at_arrival + order_quantity
    production_shortfall = max(0, required_production_quantity - stock_at_arrival_with_po)
    units_already_at_risk = max(0, -projected_stock_at_arrival)
    production_units_at_risk = int(units_already_at_risk + production_shortfall)

    # Critical component: stockout guaranteed OR safety stock violated AND production at risk
    is_critical = stockout_risk and safety_stock_violation

    # Days until stockout (from now)
    if daily_consumption > 0 and available_stock > 0:
        days_until_stockout = available_stock / daily_consumption
    elif available_stock <= 0:
        days_until_stockout = 0.0
    else:
        days_until_stockout = float("inf")

    # Risk summary
    if stockout_risk and safety_stock_violation:
        risk_summary = f"CRITICAL: Stockout projected {abs(projected_stock_at_arrival):.0f} units before arrival. Safety stock violated."
    elif stockout_risk:
        risk_summary = f"HIGH: Stockout projected {abs(projected_stock_at_arrival):.0f} units before arrival."
    elif safety_stock_violation:
        risk_summary = f"MEDIUM: Safety stock will be breached ({projected_stock_at_arrival:.0f} < {safety_stock:.0f})."
    elif production_units_at_risk > 0:
        risk_summary = f"MEDIUM: {production_units_at_risk} production units at risk after arrival."
    else:
        risk_summary = "LOW: Inventory sufficient to cover consumption until arrival."

    return {
        "projected_stock_at_arrival": round(projected_stock_at_arrival, 2),
        "available_stock": round(available_stock, 2),
        "days_until_stockout": round(days_until_stockout, 2),
        "stockout_risk": stockout_risk,
        "safety_stock_violation": safety_stock_violation,
        "production_units_at_risk": production_units_at_risk,
        "is_critical": is_critical,
        "risk_summary": risk_summary,
    }
