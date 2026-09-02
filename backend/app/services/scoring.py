from typing import Dict, List, Any
from sqlalchemy.orm import Session

from app.models.quotation import SupplierQuotation
from app.models.supplier import Supplier
from app.models.score import SupplierScore


# Metrics categorized by normalization direction
HIGHER_IS_BETTER = [
    "quality_score",
    "financial_stability_score",
    "sustainability_score",
    "capacity_flexibility_score",
]

LOWER_IS_BETTER = [
    "price",
    "lead_time_days",
    "moq",
]


def parse_payment_terms(payment_terms: str) -> float:
    """
    Convert payment terms string to a numerical score (0-10).

    Scoring strategy:
    - Net 0 (immediate): 10.0 (best - supplier waits longest)
    - Net 7: 8.0
    - Net 15: 6.0
    - Net 30: 4.0
    - Net 45: 2.5
    - Net 60: 1.0
    - Net 90 or beyond: 0.0 (worst - supplier requires payment soonest)
    - COD: 9.0
    - Other/unknown: 5.0

    This scoring rewards longer payment terms (higher is better for buyer).
    """
    term = payment_terms.strip().upper()

    if term == "COD":
        return 9.0

    if term.startswith("NET "):
        try:
            days = int(term.split()[1])
            if days <= 0:
                return 10.0
            elif days <= 7:
                return 8.0
            elif days <= 15:
                return 6.0
            elif days <= 30:
                return 4.0
            elif days <= 45:
                return 2.5
            elif days <= 60:
                return 1.0
            else:
                return 0.0
        except (ValueError, IndexError):
            return 5.0

    return 5.0


def normalize_higher_is_better(value: float, max_value: float) -> float:
    """Score = (Current_Value / Maximum_Value) × 100"""
    if max_value == 0:
        return 0.0
    return (value / max_value) * 100


def normalize_lower_is_better(value: float, min_value: float) -> float:
    """Score = (Minimum_Value / Current_Value) × 100"""
    if value == 0:
        return 0.0
    return (min_value / value) * 100


def calculate_supplier_scores(
    quotations: List[SupplierQuotation],
    weights: Dict[str, float],
) -> List[Dict[str, Any]]:
    """
    Calculate normalized scores and final weighted score for each supplier.

    Args:
        quotations: List of SupplierQuotation objects for the component.
        weights: Dictionary of metric weights (must sum to 100).

    Returns:
        List of dictionaries with supplier_id, normalized_scores, and final_score.
    """
    if not quotations:
        return []

    # Add payment_terms as a normalized metric
    all_metrics = HIGHER_IS_BETTER + LOWER_IS_BETTER + ["payment_terms"]

    # Extract values for each metric across all quotations
    metric_values = {}
    for metric in all_metrics:
        values = []
        for q in quotations:
            if metric == "payment_terms":
                values.append(parse_payment_terms(q.payment_terms))
            else:
                values.append(getattr(q, metric))
        metric_values[metric] = values

    # Calculate min/max for normalization
    metric_extremes = {}
    for metric, values in metric_values.items():
        if metric in LOWER_IS_BETTER:
            metric_extremes[metric] = {"min": min(values), "max": max(values)}
        else:
            metric_extremes[metric] = {"min": min(values), "max": max(values)}

    # Calculate normalized scores for each quotation
    results = []
    for q in quotations:
        normalized_scores = {}

        for metric in all_metrics:
            if metric == "payment_terms":
                value = parse_payment_terms(q.payment_terms)
            else:
                value = getattr(q, metric)

            if metric in HIGHER_IS_BETTER or metric == "payment_terms":
                max_val = metric_extremes[metric]["max"]
                normalized_scores[metric] = normalize_higher_is_better(value, max_val)
            else:
                min_val = metric_extremes[metric]["min"]
                normalized_scores[metric] = normalize_lower_is_better(value, min_val)

        # Calculate final weighted score
        final_score = 0.0
        for metric, weight in weights.items():
            if metric in normalized_scores:
                final_score += normalized_scores[metric] * (weight / 100)

        results.append({
            "supplier_id": q.supplier_id,
            "quotation_id": q.id,
            "normalized_scores": normalized_scores,
            "final_score": round(final_score, 4),
        })

    return results


def score_suppliers_for_component(
    db: Session,
    component_id: int,
    weights: Dict[str, float],
) -> List[Dict[str, Any]]:
    """
    Score all suppliers that have quotations for a given component.
    Stores results in the database and returns them.
    """
    from app.models.rfq import RFQ

    # Get all quotations for this component
    quotations = (
        db.query(SupplierQuotation)
        .join(RFQ, RFQ.id == SupplierQuotation.rfq_id)
        .filter(RFQ.component_id == component_id)
        .all()
    )

    if not quotations:
        return []

    # Calculate scores
    scored = calculate_supplier_scores(quotations, weights)

    # Store results in database
    stored_scores = []
    for item in scored:
        score_record = SupplierScore(
            component_id=component_id,
            supplier_id=item["supplier_id"],
            weights=weights,
            normalized_scores=item["normalized_scores"],
            final_score=item["final_score"],
        )
        db.add(score_record)
        stored_scores.append(score_record)

    db.commit()

    # Refresh to get IDs
    for record in stored_scores:
        db.refresh(record)

    return [
        {
            "id": record.id,
            "component_id": record.component_id,
            "supplier_id": record.supplier_id,
            "weights": record.weights,
            "normalized_scores": record.normalized_scores,
            "final_score": record.final_score,
            "calculated_at": record.calculated_at.isoformat() if record.calculated_at else None,
        }
        for record in stored_scores
    ]
