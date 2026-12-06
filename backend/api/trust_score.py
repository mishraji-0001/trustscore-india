from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from models.database import get_db
from models.trust_score import TrustScore
from models.user import User
from services.trust_score_service import TrustScoreCalculator
from pydantic import BaseModel
from datetime import datetime, timedelta
from typing import Dict, Optional
import uuid

router = APIRouter(prefix="/api/v1", tags=["trust-score"])
calculator = TrustScoreCalculator()

class TrustScoreRequest(BaseModel):
    user_id: uuid.UUID
    client: str  # "paytm", "phonepe", "sbi"
    data: Dict

class TrustScoreResponse(BaseModel):
    score: int
    risk_level: str
    score_breakdown: Dict
    algorithm_version: str
    calculated_at: datetime
    valid_until: datetime

@router.post("/trust-score/calculate", response_model=TrustScoreResponse)
async def calculate_trust_score(request: TrustScoreRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == request.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    score, risk_level, breakdown = calculator.calculate(request.client, request.data)
    
    trust_score = TrustScore(
        user_id=request.user_id,
        score=score,
        score_breakdown=breakdown,
        risk_level=risk_level,
        algorithm_version=calculator.ALGORITHM_VERSION,
        client=request.client,
        valid_until=datetime.utcnow() + timedelta(days=30)
    )
    
    db.add(trust_score)
    db.commit()
    db.refresh(trust_score)
    
    return TrustScoreResponse(
        score=score,
        risk_level=risk_level,
        score_breakdown=breakdown,
        algorithm_version=calculator.ALGORITHM_VERSION,
        calculated_at=trust_score.calculated_at,
        valid_until=trust_score.valid_until
    )

@router.get("/trust-score/{user_id}", response_model=TrustScoreResponse)
async def get_trust_score(user_id: uuid.UUID, client: str, db: Session = Depends(get_db)):
    trust_score = db.query(TrustScore).filter(
        TrustScore.user_id == user_id,
        TrustScore.client == client,
        TrustScore.valid_until > datetime.utcnow()
    ).order_by(TrustScore.calculated_at.desc()).first()
    
    if not trust_score:
        raise HTTPException(status_code=404, detail="Trust score not found or expired")
    
    return TrustScoreResponse(
        score=trust_score.score,
        risk_level=trust_score.risk_level,
        score_breakdown=trust_score.score_breakdown,
        algorithm_version=trust_score.algorithm_version,
        calculated_at=trust_score.calculated_at,
        valid_until=trust_score.valid_until
    )

@router.get("/trust-score/{user_id}/history")
async def get_trust_score_history(user_id: uuid.UUID, client: str, db: Session = Depends(get_db)):
    scores = db.query(TrustScore).filter(
        TrustScore.user_id == user_id,
        TrustScore.client == client
    ).order_by(TrustScore.calculated_at.desc()).limit(10).all()
    
    return [{"score": s.score, "risk_level": s.risk_level, "calculated_at": s.calculated_at} for s in scores]