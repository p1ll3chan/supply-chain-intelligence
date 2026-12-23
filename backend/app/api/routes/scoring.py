from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List

from app.database.session import get_db
from app.models.component import Component
from app.models.supplier import Supplier
from app.models.score import SupplierScore
from app.schemas.scoring import ScoringWeights, ScoredSupplier, RankedSupplier
from app.services.scoring import score_suppliers_for_component
from app.tenancy import preferences

router = APIRouter(prefix="/components", tags=["Scoring"])


@router.post("/{component_id}/score-suppliers", response_model=List[ScoredSupplier], status_code=status.HTTP_201_CREATED)
def score_suppliers(component_id: int, weights_in: ScoringWeights, db: Session = Depends(get_db)):
    """
    Score all suppliers with quotations for a given component using user-defined weights.
    Weights must sum to 100.
    """
    component = db.query(Component).filter(Component.id == component_id).first()
    if not component:
        raise HTTPException(status_code=404, detail=f"Component {component_id} not found.")

    try:
        results = score_suppliers_for_component(
            db=db,
            component_id=component_id,
            weights=weights_in.weights or preferences.of(db).scoring_weights,
        )
        return results
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Scoring failed: {str(e)}")


@router.get("/{component_id}/supplier-ranking", response_model=List[RankedSupplier])
def get_supplier_ranking(component_id: int, db: Session = Depends(get_db)):
    """
    Get suppliers ranked by their final score for a given component.
    """
    component = db.query(Component).filter(Component.id == component_id).first()
    if not component:
        raise HTTPException(status_code=404, detail=f"Component {component_id} not found.")

    # Get latest scores for this component
    scores = (
        db.query(SupplierScore)
        .filter(SupplierScore.component_id == component_id)
        .order_by(SupplierScore.final_score.desc())
        .all()
    )

    if not scores:
        return []

    # Build ranking
    ranking = []
    for idx, score in enumerate(scores, start=1):
        supplier = db.query(Supplier).filter(Supplier.id == score.supplier_id).first()
        ranking.append(RankedSupplier(
            rank=idx,
            supplier_id=score.supplier_id,
            supplier_name=supplier.supplier_name if supplier else "Unknown",
            final_score=score.final_score,
            normalized_scores=score.normalized_scores,
        ))

    return ranking
