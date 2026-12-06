from sqlalchemy import Column, String, Integer, Float, JSON, Text, DateTime
from sqlalchemy.sql import func
from models.database import Base
import uuid

def gen_id():
    return str(uuid.uuid4())

class User(Base):
    __tablename__ = "users"
    id = Column(String, primary_key=True, default=gen_id)
    pan_number = Column(String(10), unique=True, index=True)
    phone_number = Column(String(10), unique=True, index=True)
    email = Column(String(255), unique=True, index=True)
    full_name = Column(String(255))
    aadhaar_hash = Column(String(64), unique=True, index=True)
    date_of_birth = Column(String)
    address = Column(String(500))
    city = Column(String(100))
    state = Column(String(100))
    pincode = Column(String(6))
    kyc_status = Column(String, default="verified")
    is_active = Column(Integer, default=1)
    created_at = Column(String, server_default=func.now())

class TrustScore(Base):
    __tablename__ = "trust_scores"
    id = Column(String, primary_key=True, default=gen_id)
    user_id = Column(String, index=True)
    client = Column(String, nullable=False)
    score = Column(Integer, nullable=False)
    score_breakdown = Column(JSON)
    risk_level = Column(String, nullable=False)
    recommendation = Column(String)
    confidence = Column(Float, default=0.85)
    algorithm_version = Column(String(20), default="1.0.0")
    calculated_at = Column(String, server_default=func.now())
    valid_until = Column(String)

class FraudAlert(Base):
    __tablename__ = "fraud_alerts"
    id = Column(String, primary_key=True, default=gen_id)
    user_id = Column(String, index=True)
    client = Column(String)
    alert_type = Column(String)
    severity = Column(String)
    description = Column(Text)
    status = Column(String, default="active")
    created_at = Column(String, server_default=func.now())
    resolved_at = Column(String)

class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(String, primary_key=True, default=gen_id)
    user_id = Column(String)
    client = Column(String)
    action = Column(String)
    resource = Column(String)
    details = Column(JSON)
    ip_address = Column(String, default="127.0.0.1")
    timestamp = Column(String, server_default=func.now())

class DataSource(Base):
    __tablename__ = "data_sources"
    id = Column(String, primary_key=True, default=gen_id)
    user_id = Column(String, index=True)
    source_type = Column(String)
    raw_data = Column(JSON)
    confidence = Column(Float, default=0.85)
    fetched_at = Column(String, server_default=func.now())

class APILog(Base):
    __tablename__ = "api_logs"
    id = Column(String, primary_key=True, default=gen_id)
    client = Column(String)
    endpoint = Column(String)
    method = Column(String)
    status_code = Column(Integer)
    response_time_ms = Column(Integer)
    timestamp = Column(String, server_default=func.now())

class AlgorithmVersion(Base):
    __tablename__ = "algorithm_versions"
    id = Column(String, primary_key=True, default=gen_id)
    version = Column(String(20), unique=True)
    weights = Column(JSON)
    active = Column(Integer, default=0)
    created_at = Column(String, server_default=func.now())