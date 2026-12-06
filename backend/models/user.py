from sqlalchemy import Column, String, DateTime, Boolean, Integer, Float, JSON, Text
from sqlalchemy.sql import func
from models.database import Base
import uuid

def generate_uuid():
    return str(uuid.uuid4())

class User(Base):
    __tablename__ = "users"
    
    id = Column(String, primary_key=True, default=generate_uuid)
    pan_number = Column(String(10), unique=True, index=True)
    phone_number = Column(String(10), unique=True, index=True)
    email = Column(String(255), unique=True, index=True)
    full_name = Column(String(255))
    date_of_birth = Column(String)
    address = Column(String(500))
    kyc_status = Column(String, default="pending")
    is_active = Column(Integer, default=1)
    created_at = Column(String, server_default=func.now())
    updated_at = Column(String)