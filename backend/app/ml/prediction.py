"""
Prediction Service for Inventory Arrival Prediction.

Provides predictions using trained ML models.
"""
import numpy as np
import pandas as pd
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session

from app.models.purchase_order import PurchaseOrder, POStatus
from app.ml.feature_engineering import extract_features_from_po
from app.ml.model_training import get_model_trainer, load_trained_models


# Risk level thresholds
RISK_THRESHOLDS = {
    "low": 0.3,
    "medium": 0.6,
    "high": 1.0,
}


def determine_risk_level(delay_probability: float) -> str:
    """Determine risk level based on delay probability."""
    if delay_probability < RISK_THRESHOLDS["low"]:
        return "low"
    elif delay_probability < RISK_THRESHOLDS["medium"]:
        return "medium"
    else:
        return "high"


def predict_inventory_arrival(
    db: Session,
    purchase_order: PurchaseOrder,
) -> Dict[str, Any]:
    """
    Predict inventory arrival date for a purchase order.

    Args:
        db: Database session
        purchase_order: PurchaseOrder object

    Returns:
        Dictionary with prediction results
    """
    # Extract features
    features = extract_features_from_po(db, purchase_order)

    # Convert to DataFrame
    feature_df = pd.DataFrame([features])

    # Get model trainer
    trainer = get_model_trainer()

    # Try to load models if not already loaded
    if trainer.best_regression_model is None:
        try:
            load_trained_models()
        except (FileNotFoundError, EOFError):
            # Models not trained yet, train them
            from app.ml.model_training import train_models
            train_models()

    # Make predictions
    predicted_days = trainer.best_regression_model.predict(feature_df)[0]
    delay_probability = trainer.best_classification_model.predict_proba(feature_df)[0][1]

    # Calculate predicted arrival date
    order_date = purchase_order.order_date or datetime.now(timezone.utc)
    if order_date.tzinfo is None:
        order_date = order_date.replace(tzinfo=timezone.utc)
    predicted_arrival_date = order_date + timedelta(days=max(1, int(np.ceil(predicted_days))))

    # Calculate days remaining
    now = datetime.now(timezone.utc)
    days_remaining = max(0, (predicted_arrival_date - now).days)

    # Determine risk level
    risk_level = determine_risk_level(delay_probability)

    # Get required inventory date
    required_date = purchase_order.required_inventory_date
    if required_date and required_date.tzinfo is None:
        required_date = required_date.replace(tzinfo=timezone.utc)
    is_late = predicted_arrival_date > required_date if required_date else False

    return {
        "purchase_order_id": purchase_order.id,
        "po_number": purchase_order.po_number,
        "predicted_arrival_date": predicted_arrival_date.isoformat(),
        "predicted_days_remaining": days_remaining,
        "delay_probability": round(float(delay_probability), 4),
        "risk_level": risk_level,
        "is_predicted_late": is_late,
        "required_inventory_date": required_date.isoformat() if required_date else None,
        "order_date": order_date.isoformat(),
        "model_info": {
            "regression_model": trainer.best_regression_model.__class__.__name__,
            "classification_model": trainer.best_classification_model.__class__.__name__,
            "data_label": "SYNTHETIC DATA - For demonstration purposes only",
        },
    }


def predict_from_features(features: Dict[str, Any]) -> Dict[str, Any]:
    """
    Make predictions directly from features (for testing).

    Args:
        features: Dictionary of features

    Returns:
        Dictionary with prediction results
    """
    feature_df = pd.DataFrame([features])

    trainer = get_model_trainer()

    if trainer.best_regression_model is None:
        try:
            load_trained_models()
        except (FileNotFoundError, EOFError):
            from app.ml.model_training import train_models
            train_models()

    predicted_days = trainer.best_regression_model.predict(feature_df)[0]
    delay_probability = trainer.best_classification_model.predict_proba(feature_df)[0][1]

    risk_level = determine_risk_level(delay_probability)

    return {
        "predicted_days": round(float(predicted_days), 2),
        "delay_probability": round(float(delay_probability), 4),
        "risk_level": risk_level,
    }
