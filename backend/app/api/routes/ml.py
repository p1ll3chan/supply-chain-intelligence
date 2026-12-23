from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import Dict, Any

from app.database.session import get_db
from app.models.purchase_order import PurchaseOrder, POStatus
from app.schemas.ml import PredictionResponse, TrainingResponse
from app.ml.prediction import predict_inventory_arrival
from app.ml.model_training import train_models

router = APIRouter(prefix="/ml", tags=["Machine Learning"])


@router.post("/train", response_model=TrainingResponse)
def train_models_endpoint(n_samples: int = 1000):
    """
    Train ML models using synthetic data.

    All training data is SYNTHETIC and clearly labeled as such.
    """
    try:
        metrics = train_models(n_samples=n_samples)
        return metrics
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Training failed: {str(e)}"
        )


@router.get("/purchase-orders/{po_id}/prediction", response_model=PredictionResponse)
def get_prediction(po_id: int, db: Session = Depends(get_db)):
    """
    Get inventory arrival prediction for a purchase order.

    Returns predicted arrival date, delay probability, and risk level.
    """
    # Get purchase order
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    if not po:
        raise HTTPException(status_code=404, detail=f"Purchase order {po_id} not found.")

    # Only predict for active orders
    if po.status in [POStatus.DELIVERED, POStatus.CANCELLED]:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot predict for {po.status.value} orders."
        )

    # Plans with delivery predictions are unlimited; others have a monthly allowance
    from app import billing
    if "delivery_predictions" not in billing.current_plan(db).features:
        billing.consume(db, "predictions_per_month")
        db.commit()
    try:
        prediction = predict_inventory_arrival(db, po)
        return prediction
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Prediction failed: {str(e)}"
        )
