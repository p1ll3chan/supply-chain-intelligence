from pydantic import BaseModel, ConfigDict, Field, model_validator
from datetime import datetime
from typing import Dict


class ScoringWeights(BaseModel):
    weights: Dict[str, float] = Field(
        ...,
        description="Metric weights as percentages. Must sum to 100.",
    )

    @model_validator(mode="after")
    def validate_weights_sum_to_100(self) -> "ScoringWeights":
        total = sum(self.weights.values())
        if abs(total - 100.0) > 0.01:
            raise ValueError(
                f"Weights must sum to 100, got {total:.2f}"
            )
        return self


class ScoredSupplier(BaseModel):
    id: int
    component_id: int
    supplier_id: int
    weights: Dict[str, float]
    normalized_scores: Dict[str, float]
    final_score: float
    calculated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class RankedSupplier(BaseModel):
    rank: int
    supplier_id: int
    supplier_name: str
    final_score: float
    normalized_scores: Dict[str, float]

    model_config = ConfigDict(from_attributes=True)
