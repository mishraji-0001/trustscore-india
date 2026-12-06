from sqlalchemy import Column, String, DateTime, Integer, JSON
from sqlalchemy.sql import func
from models.database import Base
import uuid

def generate_uuid():
    return str(uuid.uuid4())

class TrustScore(Base):
    __tablename__ = "trust_scores"
    
    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, index=True)
    score = Column(Integer, nullable=False)
    score_breakdown = Column(JSON)
    risk_level = Column(String, nullable=False)
    algorithm_version = Column(String(20), nullable=False)
    client = Column(String, nullable=False)
    calculated_at = Column(String, server_default=func.now())
    valid_until = Column(String, nullable=False)