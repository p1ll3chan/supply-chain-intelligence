from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional, Dict, Any


class PredictionResponse(BaseModel):
    purchase_order_id: int
    po_number: str
    predicted_arrival_date: str
    predicted_days_remaining: int
    delay_probability: float
    risk_level: str
    is_predicted_late: bool
    required_inventory_date: Optional[str] = None
    order_date: str
    model_info: Dict[str, Any]


class TrainingResponse(BaseModel):
    regression_metrics: Dict[str, Dict[str, float]]
    classification_metrics: Dict[str, Dict[str, float]]
    best_regression_model: str
    best_classification_model: str
    data_label: str
    n_samples: int
    random_seed: int
