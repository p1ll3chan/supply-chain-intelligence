from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.buyer import BuyerProfile
from app.schemas.platform import BuyerProfileCreate, BuyerProfileResponse, BuyerProfileUpdate
from app.services import ai_providers
from app.services.geo import geocode
from app.services.recommendation import recommend_suppliers

router = APIRouter(tags=["Buyer Profiles & Recommendations"])


def _fill_coords(profile: BuyerProfile) -> None:
    if profile.delivery_latitude is None or profile.delivery_longitude is None:
        point = geocode(profile.delivery_city, profile.delivery_state)
        if point:
            profile.delivery_latitude, profile.delivery_longitude = point


@router.post("/buyers", response_model=BuyerProfileResponse, status_code=status.HTTP_201_CREATED)
def create_buyer(body: BuyerProfileCreate, db: Session = Depends(get_db)):
    profile = BuyerProfile(**body.model_dump())
    _fill_coords(profile)
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


@router.get("/buyers", response_model=List[BuyerProfileResponse])
def list_buyers(db: Session = Depends(get_db)):
    return db.query(BuyerProfile).order_by(BuyerProfile.id).all()


@router.get("/buyers/{buyer_id}", response_model=BuyerProfileResponse)
def get_buyer(buyer_id: int, db: Session = Depends(get_db)):
    p = db.get(BuyerProfile, buyer_id)
    if not p:
        raise HTTPException(404, f"Buyer profile {buyer_id} not found.")
    return p


@router.patch("/buyers/{buyer_id}", response_model=BuyerProfileResponse)
def update_buyer(buyer_id: int, body: BuyerProfileUpdate, db: Session = Depends(get_db)):
    p = db.get(BuyerProfile, buyer_id)
    if not p:
        raise HTTPException(404, f"Buyer profile {buyer_id} not found.")
    changes = body.model_dump(exclude_unset=True)
    if "delivery_city" in changes or "delivery_state" in changes:
        if "delivery_latitude" not in changes:
            p.delivery_latitude = p.delivery_longitude = None
    for k, v in changes.items():
        setattr(p, k, v)
    _fill_coords(p)
    db.commit()
    db.refresh(p)
    return p


@router.get("/components/{component_id}/recommendations")
def get_recommendations(component_id: int, buyer_profile_id: Optional[int] = None, query: Optional[str] = None,
                        top_n: int = 10, db: Session = Depends(get_db)):
    """
    Rank this material's suppliers from the buyer's perspective: their priorities and constraints,
    plus evidence retrieved from supplier documents (RAG). Each result explains its score.
    """
    buyer = None
    if buyer_profile_id is not None:
        buyer = db.get(BuyerProfile, buyer_profile_id)
        if not buyer:
            raise HTTPException(404, f"Buyer profile {buyer_profile_id} not found.")
    try:
        return recommend_suppliers(db, component_id, buyer, ai_providers.embedding(), query=query,
                                   top_n=max(1, min(top_n, 50)))
    except ValueError as e:
        raise HTTPException(404, str(e))
