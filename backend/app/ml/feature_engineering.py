"""
Feature Engineering for Supply Chain ML Models.

Transforms raw data into features suitable for ML model training.
"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Tuple
from sqlalchemy.orm import Session

from app.models.purchase_order import PurchaseOrder, POStatus
from app.models.supplier import Supplier, SupplierComponent
from app.models.component import Component
from app.models.quotation import SupplierQuotation
from app.ml.synthetic_data import COMPONENT_CATEGORIES


# Category encoding mapping
CATEGORY_ENCODING = {cat: idx for idx, cat in enumerate(COMPONENT_CATEGORIES)}

# Status encoding mapping
STATUS_ENCODING = {
    "DRAFT": 0,
    "APPROVED": 1,
    "PLACED": 2,
    "IN_PROGRESS": 3,
    "DELIVERED": 4,
    "CANCELLED": 5,
}


def encode_component_category(category: str) -> int:
    """Encode component category as integer."""
    return CATEGORY_ENCODING.get(category, len(COMPONENT_ENCODING))


def prepare_training_data(df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.Series, pd.Series]:
    """
    Prepare synthetic data for model training.

    Args:
        df: Raw synthetic DataFrame

    Returns:
        Tuple of (features, regression_target, classification_target)
    """
    # Encode categorical features
    df = df.copy()
    df["component_category_encoded"] = df["component_category"].map(
        lambda x: CATEGORY_ENCODING.get(x, 0)
    )

    # Select feature columns
    feature_cols = [
        "supplier_reliability",
        "historical_on_time_rate",
        "historical_delay_rate",
        "quality_score",
        "financial_stability",
        "capacity_flexibility",
        "quoted_lead_time",
        "order_quantity",
        "moq_ratio",
        "component_category_encoded",
    ]

    X = df[feature_cols]
    y_regression = df["days_until_availability"]
    y_classification = df["missed_required_date"]

    return X, y_regression, y_classification


def extract_features_from_po(
    db: Session,
    purchase_order: PurchaseOrder,
) -> Dict[str, Any]:
    """
    Extract features from a purchase order for prediction.

    Args:
        db: Database session
        purchase_order: PurchaseOrder object

    Returns:
        Dictionary of features
    """
    # Get supplier info
    supplier = db.query(Supplier).filter(Supplier.id == purchase_order.supplier_id).first()

    # Get supplier-component link for reliability metrics
    link = (
        db.query(SupplierComponent)
        .filter(
            SupplierComponent.supplier_id == purchase_order.supplier_id,
            SupplierComponent.component_id == purchase_order.component_id,
        )
        .first()
    )

    # Get component info
    component = db.query(Component).filter(Component.id == purchase_order.component_id).first()

    # Get quotation info
    quotation = db.query(SupplierQuotation).filter(
        SupplierQuotation.id == purchase_order.quotation_id
    ).first()

    # Calculate features
    # Use confidence_score as reliability proxy
    supplier_reliability = link.confidence_score if link else 0.75

    # Use quality_score from quotation
    quality_score = quotation.quality_score if quotation else 7.0

    # Use financial_stability from quotation
    financial_stability = quotation.financial_stability_score if quotation else 7.0

    # Use capacity_flexibility from quotation
    capacity_flexibility = quotation.capacity_flexibility_score if quotation else 7.0

    # Quoted lead time from quotation
    quoted_lead_time = quotation.lead_time_days if quotation else 14

    # MOQ ratio
    moq = quotation.moq if quotation else 100
    moq_ratio = purchase_order.quantity / moq if moq > 0 else 1.0

    # Component category encoding
    component_category = component.component_category if component else "Unknown"
    category_encoded = CATEGORY_ENCODING.get(component_category, 0)

    features = {
        "supplier_reliability": supplier_reliability,
        "historical_on_time_rate": supplier_reliability,  # Proxy
        "historical_delay_rate": 1.0 - supplier_reliability,
        "quality_score": quality_score,
        "financial_stability": financial_stability,
        "capacity_flexibility": capacity_flexibility,
        "quoted_lead_time": quoted_lead_time,
        "order_quantity": purchase_order.quantity,
        "moq_ratio": moq_ratio,
        "component_category_encoded": category_encoded,
    }

    return features
