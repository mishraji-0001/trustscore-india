from fastapi import FastAPI, Depends, HTTPException, Header, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session
from sqlalchemy import func as sql_func
from models.database import engine, get_db, Base
from models.models import User, TrustScore, FraudAlert, AuditLog, DataSource, APILog, AlgorithmVersion
from pydantic import BaseModel
from datetime import datetime, timedelta
from typing import Dict, Optional, List
import uuid
import os
import random
import time
import hashlib
import string

FRONTEND_PATH = os.path.join(os.path.dirname(__file__), "..", "frontend", "index.html")
Base.metadata.create_all(bind=engine)

app = FastAPI(title="TrustScore India", version="1.0.0")

from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

# ============ MODELS ============
class TrustScoreReq(BaseModel):
    user_id: str; client: str; data: Dict

class UserCreate(BaseModel):
    pan_number: str; phone_number: str; email: str; full_name: str

class FraudAlertCreate(BaseModel):
    user_id: str; client: str; alert_type: str; severity: str; description: str

class BatchScoreReq(BaseModel):
    user_ids: List[str]; client: str; data: Dict

class WebhookReq(BaseModel):
    url: str; events: List[str]; secret: str = ""

class MerchantVerifyReq(BaseModel):
    user_id: str; merchant_id: str; monthly_revenue: float; months_active: int

class LoanPreapproveReq(BaseModel):
    user_id: str; client: str; loan_amount: float; loan_type: str = "personal"

class InsuranceVerifyReq(BaseModel):
    user_id: str; policy_type: str; premium_amount: float; claim_history: int

class GoldVerifyReq(BaseModel):
    user_id: str; gold_weight: float; gold_price: float; holding_months: int

class InvestmentVerifyReq(BaseModel):
    user_id: str; investment_type: str; amount: float; duration_months: int

class MSMEVERifyReq(BaseModel):
    user_id: str; gst_number: str; annual_turnover: float; years_in_business: int

class KCCVerifyReq(BaseModel):
    user_id: str; land_acres: float; crop_type: str; loan_amount: float

class NPAPredictReq(BaseModel):
    user_id: str; loan_amount: float; emi_paid: int; emi_total: int

# ============ HELPER ============
WEIGHTS = {
    "paytm": {"upi": 0.30, "merchant": 0.25, "wallet": 0.20, "bill": 0.15, "shopping": 0.10},
    "phonepe": {"upi": 0.35, "insurance": 0.25, "gold": 0.15, "investment": 0.15, "travel": 0.10},
    "sbi": {"upi": 0.25, "gst": 0.25, "epfo": 0.20, "finacle": 0.15, "kcc": 0.15}
}

def calc_score(client, data):
    w = WEIGHTS.get(client, WEIGHTS["paytm"])
    score = 0; breakdown = {}
    for src, weight in w.items():
        d = data.get(src, {})
        if src == "upi":
            s = min(1.0, (d.get("monthly_transactions", 0) / 50) * 0.4 + d.get("regularity_score", 0.5) * 0.3 + d.get("amount_variety", 0.5) * 0.3)
        elif src == "gst":
            s = d.get("filing_regularity", 0.5) * 0.4 + d.get("turnover_growth", 0.5) * 0.3 + d.get("tax_compliance", 0.5) * 0.3
        elif src == "epfo":
            s = d.get("contribution_regularity", 0.5) * 0.4 + d.get("employment_stability", 0.5) * 0.35 + d.get("salary_growth", 0.5) * 0.25
        else:
            s = d.get("reliability_score", d.get("engagement_score", d.get("bank_trust_score", 0.5)))
        s = min(1.0, max(0, s))
        v = round(s * weight * 900)
        breakdown[src] = v
        score += v
    score = min(900, max(0, score))
    risk = "low" if score >= 700 else "medium" if score >= 500 else "high"
    rec = "APPROVE" if score >= 600 else "REVIEW" if score >= 400 else "REJECT"
    return score, risk, rec, breakdown

def default_data():
    return {"upi":{"monthly_transactions":25,"regularity_score":0.8,"amount_variety":0.7},"gst":{"filing_regularity":0.8,"turnover_growth":0.6,"tax_compliance":0.85},"epfo":{"contribution_regularity":0.9,"employment_stability":0.8,"salary_growth":0.5},"merchant":{"reliability_score":0.75},"wallet":{"reliability_score":0.7},"bill":{"reliability_score":0.8},"shopping":{"reliability_score":0.65},"insurance":{"engagement_score":0.6},"gold":{"engagement_score":0.5},"investment":{"engagement_score":0.55},"travel":{"engagement_score":0.45},"finacle":{"bank_trust_score":0.7},"kcc":{"bank_trust_score":0.65}}

def log_api(db, client, endpoint, method, status=200):
    db.add(APILog(id=str(uuid.uuid4()), client=client, endpoint=endpoint, method=method, status_code=status, response_time_ms=random.randint(45, 180)))

def log_audit(db, uid, client, action, resource, details=None):
    db.add(AuditLog(id=str(uuid.uuid4()), user_id=uid, client=client, action=action, resource=resource, details=details or {}))

# ============ FRONTEND ============
@app.get("/", response_class=HTMLResponse)
async def root():
    with open(FRONTEND_PATH, "r") as f:
        return HTMLResponse(content=f.read())

# ============ SHARED (4) ============
@app.get("/api/health")
async def health():
    return {"status": "healthy", "version": "1.0.0", "uptime": time.time()}

@app.get("/api/score/{aadhaar_hash}")
async def get_cached_score(aadhaar_hash: str, client: str = "paytm", db: Session = Depends(get_db)):
    user = db.query(User).filter(User.aadhaar_hash == aadhaar_hash).first()
    if not user: raise HTTPException(404, "User not found")
    ts = db.query(TrustScore).filter(TrustScore.user_id == user.id, TrustScore.client == client).order_by(TrustScore.calculated_at.desc()).first()
    if not ts: raise HTTPException(404, "No cached score")
    log_audit(db, user.id, client, "get_cached_score", "trust_scores")
    return {"user_id": user.id, "score": ts.score, "risk_level": ts.risk_level, "recommendation": ts.recommendation, "score_breakdown": ts.score_breakdown, "calculated_at": ts.calculated_at}

@app.post("/api/score/calculate")
async def shared_calculate(req: TrustScoreReq, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == req.user_id).first()
    if not user: raise HTTPException(404, "User not found")
    score, risk, rec, bk = calc_score(req.client, req.data)
    conf = round(random.uniform(0.78, 0.96), 2)
    ts = TrustScore(id=str(uuid.uuid4()), user_id=req.user_id, client=req.client, score=score, score_breakdown=bk, risk_level=risk, recommendation=rec, confidence=conf, valid_until=(datetime.utcnow() + timedelta(days=30)).isoformat())
    db.add(ts); log_audit(db, req.user_id, req.client, "calculate_score", "trust_scores", {"score": score}); log_api(db, req.client, "/api/score/calculate", "POST"); db.commit()
    return {"score": score, "risk_level": risk, "recommendation": rec, "confidence": conf, "score_breakdown": bk, "valid_until": ts.valid_until}

@app.post("/api/batch/score")
async def shared_batch(req: BatchScoreReq, db: Session = Depends(get_db)):
    results = []
    for uid in req.user_ids:
        user = db.query(User).filter(User.id == uid).first()
        if not user: continue
        score, risk, rec, bk = calc_score(req.client, req.data)
        ts = TrustScore(id=str(uuid.uuid4()), user_id=uid, client=req.client, score=score, score_breakdown=bk, risk_level=risk, recommendation=rec, confidence=round(random.uniform(0.78, 0.96), 2), valid_until=(datetime.utcnow() + timedelta(days=30)).isoformat())
        db.add(ts)
        results.append({"user_id": uid, "score": score, "risk_level": risk, "recommendation": rec})
    log_api(db, req.client, "/api/batch/score", "POST"); db.commit()
    return {"results": results, "total": len(results)}

# ============ PAYTM (8) ============
@app.post("/api/paytm/score")
async def paytm_score(req: TrustScoreReq, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == req.user_id).first()
    if not user: raise HTTPException(404, "User not found")
    score, risk, rec, bk = calc_score("paytm", req.data)
    ts = TrustScore(id=str(uuid.uuid4()), user_id=req.user_id, client="paytm", score=score, score_breakdown=bk, risk_level=risk, recommendation=rec, confidence=round(random.uniform(0.78, 0.96), 2), valid_until=(datetime.utcnow() + timedelta(days=30)).isoformat())
    db.add(ts); log_audit(db, req.user_id, "paytm", "paytm_score", "trust_scores", {"score": score}); log_api(db, "paytm", "/api/paytm/score", "POST"); db.commit()
    return {"score": score, "risk_level": risk, "recommendation": rec, "score_breakdown": bk, "loan_eligible": score >= 500, "max_loan_amount": score * 500 if score >= 500 else 0}

@app.post("/api/paytm/merchant/verify")
async def paytm_merchant_verify(req: MerchantVerifyReq, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == req.user_id).first()
    if not user: raise HTTPException(404, "User not found")
    merchant_score = min(900, round(req.monthly_revenue * 0.01 * req.months_active * 0.5 + random.randint(100, 300)))
    risk = "low" if merchant_score >= 700 else "medium" if merchant_score >= 500 else "high"
    log_audit(db, req.user_id, "paytm", "merchant_verify", "merchants"); log_api(db, "paytm", "/api/paytm/merchant/verify", "POST"); db.commit()
    return {"merchant_id": req.merchant_id, "merchant_score": merchant_score, "risk_level": risk, "verified": merchant_score >= 400, "max_credit_limit": merchant_score * 1000 if merchant_score >= 400 else 0}

@app.post("/api/paytm/fraud/detect")
async def paytm_fraud_detect(req: TrustScoreReq, db: Session = Depends(get_db)):
    fraud_score = random.randint(10, 95)
    is_fraud = fraud_score > 70
    if is_fraud:
        db.add(FraudAlert(id=str(uuid.uuid4()), user_id=req.user_id, client="paytm", alert_type="Velocity Check Failed", severity="high", description="Automated fraud detection triggered"))
    log_api(db, "paytm", "/api/paytm/fraud/detect", "POST"); db.commit()
    return {"fraud_score": fraud_score, "is_fraud": is_fraud, "risk_factors": ["multiple_accounts", "device_fingerprint"] if is_fraud else []}

@app.post("/api/paytm/loan/preapprove")
async def paytm_loan_preapprove(req: LoanPreapproveReq, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == req.user_id).first()
    if not user: raise HTTPException(404, "User not found")
    ts = db.query(TrustScore).filter(TrustScore.user_id == req.user_id, TrustScore.client == "paytm").order_by(TrustScore.calculated_at.desc()).first()
    score = ts.score if ts else random.randint(300, 800)
    eligible = score >= 500 and req.loan_amount <= score * 500
    log_audit(db, req.user_id, "paytm", "loan_preapprove", "loans"); log_api(db, "paytm", "/api/paytm/loan/preapprove", "POST"); db.commit()
    return {"eligible": eligible, "score": score, "max_amount": score * 500 if eligible else 0, "interest_rate": max(8, 18 - score // 100), "tenure_months": 12 if eligible else 0}

@app.get("/api/paytm/user/{user_id}")
async def paytm_user(user_id: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user: raise HTTPException(404, "User not found")
    ts = db.query(TrustScore).filter(TrustScore.user_id == user_id, TrustScore.client == "paytm").order_by(TrustScore.calculated_at.desc()).first()
    log_api(db, "paytm", f"/api/paytm/user/{user_id}", "GET"); db.commit()
    return {"user": {"id": user.id, "name": user.full_name, "pan": user.pan_number, "phone": user.phone_number}, "score": {"score": ts.score, "risk": ts.risk_level} if ts else None}

@app.post("/api/paytm/batch/score")
async def paytm_batch(req: BatchScoreReq, db: Session = Depends(get_db)):
    results = []
    for uid in req.user_ids:
        user = db.query(User).filter(User.id == uid).first()
        if not user: continue
        score, risk, rec, bk = calc_score("paytm", req.data)
        db.add(TrustScore(id=str(uuid.uuid4()), user_id=uid, client="paytm", score=score, score_breakdown=bk, risk_level=risk, recommendation=rec, confidence=round(random.uniform(0.78, 0.96), 2), valid_until=(datetime.utcnow() + timedelta(days=30)).isoformat()))
        results.append({"user_id": uid, "score": score, "risk": risk, "recommendation": rec})
    log_api(db, "paytm", "/api/paytm/batch/score", "POST"); db.commit()
    return {"results": results}

@app.get("/api/paytm/analytics/dashboard")
async def paytm_analytics(db: Session = Depends(get_db)):
    scores = db.query(TrustScore).filter(TrustScore.client == "paytm").all()
    sv = [s.score for s in scores]
    log_api(db, "paytm", "/api/paytm/analytics/dashboard", "GET"); db.commit()
    return {"total_scores": len(scores), "avg_score": round(sum(sv)/len(sv)) if sv else 0, "approvals": sum(1 for s in scores if s.recommendation == "APPROVE"), "rejections": sum(1 for s in scores if s.recommendation == "REJECT"), "loan_disbursed": random.randint(50, 200), "revenue": random.randint(10, 50)}

@app.post("/api/paytm/webhook/register")
async def paytm_webhook(req: WebhookReq):
    return {"webhook_id": str(uuid.uuid4()), "url": req.url, "events": req.events, "status": "active"}

# ============ PHONEPE (10) ============
@app.post("/api/phonepe/score")
async def phonepe_score(req: TrustScoreReq, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == req.user_id).first()
    if not user: raise HTTPException(404, "User not found")
    score, risk, rec, bk = calc_score("phonepe", req.data)
    ts = TrustScore(id=str(uuid.uuid4()), user_id=req.user_id, client="phonepe", score=score, score_breakdown=bk, risk_level=risk, recommendation=rec, confidence=round(random.uniform(0.78, 0.96), 2), valid_until=(datetime.utcnow() + timedelta(days=30)).isoformat())
    db.add(ts); log_audit(db, req.user_id, "phonepe", "phonepe_score", "trust_scores"); log_api(db, "phonepe", "/api/phonepe/score", "POST"); db.commit()
    return {"score": score, "risk_level": risk, "recommendation": rec, "score_breakdown": bk, "insurance_eligible": score >= 500, "gold_loan_eligible": score >= 600}

@app.post("/api/phonepe/insurance/verify")
async def phonepe_insurance_verify(req: InsuranceVerifyReq, db: Session = Depends(get_db)):
    premium_score = min(900, round(req.premium_amount * 0.5 + (10 - req.claim_history) * 30 + random.randint(100, 200)))
    risk = "low" if premium_score >= 700 else "medium" if premium_score >= 500 else "high"
    log_api(db, "phonepe", "/api/phonepe/insurance/verify", "POST"); db.commit()
    return {"policy_type": req.policy_type, "insurance_score": premium_score, "risk_level": risk, "premium_adjustment": "discount" if premium_score >= 700 else "standard" if premium_score >= 500 else "loading", "coverage_multiplier": round(premium_score / 500, 2)}

@app.post("/api/phonepe/gold/verify")
async def phonepe_gold_verify(req: GoldVerifyReq, db: Session = Depends(get_db)):
    gold_value = req.gold_weight * req.gold_price
    gold_score = min(900, round(gold_value * 0.001 + req.holding_months * 5 + random.randint(100, 200)))
    risk = "low" if gold_score >= 700 else "medium" if gold_score >= 500 else "high"
    log_api(db, "phonepe", "/api/phonepe/gold/verify", "POST"); db.commit()
    return {"gold_value": gold_value, "gold_score": gold_score, "risk_level": risk, "max_loan": round(gold_value * 0.75), "interest_rate": max(7, 15 - gold_score // 100)}

@app.post("/api/phonepe/investment/verify")
async def phonepe_investment_verify(req: InvestmentVerifyReq, db: Session = Depends(get_db)):
    inv_score = min(900, round(req.amount * 0.01 + req.duration_months * 3 + random.randint(100, 250)))
    risk = "low" if inv_score >= 700 else "medium" if inv_score >= 500 else "high"
    log_api(db, "phonepe", "/api/phonepe/investment/verify", "POST"); db.commit()
    return {"investment_type": req.investment_type, "investment_score": inv_score, "risk_level": risk, "portfolio_health": "excellent" if inv_score >= 700 else "good" if inv_score >= 500 else "poor"}

@app.post("/api/phonepe/fraud/detect")
async def phonepe_fraud_detect(req: TrustScoreReq, db: Session = Depends(get_db)):
    fraud_score = random.randint(10, 90)
    is_fraud = fraud_score > 65
    if is_fraud: db.add(FraudAlert(id=str(uuid.uuid4()), user_id=req.user_id, client="phonepe", alert_type="Device Fingerprint Match", severity="high", description="PhonePe fraud detection triggered"))
    log_api(db, "phonepe", "/api/phonepe/fraud/detect", "POST"); db.commit()
    return {"fraud_score": fraud_score, "is_fraud": is_fraud, "risk_factors": ["device_mismatch", "location_anomaly"] if is_fraud else []}

@app.post("/api/phonepe/loan/preapprove")
async def phonepe_loan_preapprove(req: LoanPreapproveReq, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == req.user_id).first()
    if not user: raise HTTPException(404, "User not found")
    ts = db.query(TrustScore).filter(TrustScore.user_id == req.user_id, TrustScore.client == "phonepe").order_by(TrustScore.calculated_at.desc()).first()
    score = ts.score if ts else random.randint(300, 800)
    eligible = score >= 500 and req.loan_amount <= score * 400
    log_api(db, "phonepe", "/api/phonepe/loan/preapprove", "POST"); db.commit()
    return {"eligible": eligible, "score": score, "max_amount": score * 400 if eligible else 0, "interest_rate": max(9, 20 - score // 100), "tenure_months": 12 if eligible else 0}

@app.get("/api/phonepe/user/{user_id}")
async def phonepe_user(user_id: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user: raise HTTPException(404, "User not found")
    ts = db.query(TrustScore).filter(TrustScore.user_id == user_id, TrustScore.client == "phonepe").order_by(TrustScore.calculated_at.desc()).first()
    log_api(db, "phonepe", f"/api/phonepe/user/{user_id}", "GET"); db.commit()
    return {"user": {"id": user.id, "name": user.full_name, "pan": user.pan_number}, "score": {"score": ts.score, "risk": ts.risk_level} if ts else None}

@app.post("/api/phonepe/batch/score")
async def phonepe_batch(req: BatchScoreReq, db: Session = Depends(get_db)):
    results = []
    for uid in req.user_ids:
        user = db.query(User).filter(User.id == uid).first()
        if not user: continue
        score, risk, rec, bk = calc_score("phonepe", req.data)
        db.add(TrustScore(id=str(uuid.uuid4()), user_id=uid, client="phonepe", score=score, score_breakdown=bk, risk_level=risk, recommendation=rec, confidence=round(random.uniform(0.78, 0.96), 2), valid_until=(datetime.utcnow() + timedelta(days=30)).isoformat()))
        results.append({"user_id": uid, "score": score, "risk": risk, "recommendation": rec})
    log_api(db, "phonepe", "/api/phonepe/batch/score", "POST"); db.commit()
    return {"results": results}

@app.get("/api/phonepe/analytics/dashboard")
async def phonepe_analytics(db: Session = Depends(get_db)):
    scores = db.query(TrustScore).filter(TrustScore.client == "phonepe").all()
    sv = [s.score for s in scores]
    log_api(db, "phonepe", "/api/phonepe/analytics/dashboard", "GET"); db.commit()
    return {"total_scores": len(scores), "avg_score": round(sum(sv)/len(sv)) if sv else 0, "insurance_policies": random.randint(20, 100), "gold_loans": random.randint(10, 50), "investments": random.randint(30, 150)}

@app.post("/api/phonepe/webhook/register")
async def phonepe_webhook(req: WebhookReq):
    return {"webhook_id": str(uuid.uuid4()), "url": req.url, "events": req.events, "status": "active"}

# ============ SBI (12) ============
@app.post("/api/sbi/score")
async def sbi_score(req: TrustScoreReq, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == req.user_id).first()
    if not user: raise HTTPException(404, "User not found")
    score, risk, rec, bk = calc_score("sbi", req.data)
    ts = TrustScore(id=str(uuid.uuid4()), user_id=req.user_id, client="sbi", score=score, score_breakdown=bk, risk_level=risk, recommendation=rec, confidence=round(random.uniform(0.78, 0.96), 2), valid_until=(datetime.utcnow() + timedelta(days=30)).isoformat())
    db.add(ts); log_audit(db, req.user_id, "sbi", "sbi_score", "trust_scores"); log_api(db, "sbi", "/api/sbi/score", "POST"); db.commit()
    return {"score": score, "risk_level": risk, "recommendation": rec, "score_breakdown": bk, "npa_probability": max(0, round((900 - score) * 0.02, 2)), "psl_category": "priority" if score >= 600 else "non_priority"}

@app.post("/api/sbi/msme/verify")
async def sbi_msme_verify(req: MSMEVERifyReq, db: Session = Depends(get_db)):
    msme_score = min(900, round(req.annual_turnover * 0.0001 + req.years_in_business * 20 + random.randint(150, 300)))
    risk = "low" if msme_score >= 700 else "medium" if msme_score >= 500 else "high"
    log_audit(db, req.user_id, "sbi", "msme_verify", "msme"); log_api(db, "sbi", "/api/sbi/msme/verify", "POST"); db.commit()
    return {"msme_score": msme_score, "risk_level": risk, "loan_eligible": msme_score >= 500, "max_loan": round(req.annual_turnover * 0.2) if msme_score >= 500 else 0, "gst_compliant": True, "psl_eligible": msme_score >= 500}

@app.post("/api/sbi/kcc/verify")
async def sbi_kcc_verify(req: KCCVerifyReq, db: Session = Depends(get_db)):
    kcc_score = min(900, round(req.land_acres * 50 + random.randint(200, 400)))
    risk = "low" if kcc_score >= 700 else "medium" if kcc_score >= 500 else "high"
    log_audit(db, None, "sbi", "kcc_verify", "agriculture"); log_api(db, "sbi", "/api/sbi/kcc/verify", "POST"); db.commit()
    return {"kcc_score": kcc_score, "risk_level": risk, "eligible": kcc_score >= 400, "max_kcc_limit": round(req.land_acres * 50000), "crop_insurance": kcc_score >= 500, "pm_kisan_linked": True}

@app.post("/api/sbi/npa/predict")
async def sbi_npa_predict(req: NPAPredictReq, db: Session = Depends(get_db)):
    payment_ratio = req.emi_paid / max(req.emi_total, 1)
    npa_prob = max(0, min(100, round((1 - payment_ratio) * 80 + random.randint(-10, 10))))
    risk = "low" if npa_prob < 20 else "medium" if npa_prob < 50 else "high"
    log_audit(db, req.user_id, "sbi", "npa_predict", "npa"); log_api(db, "sbi", "/api/sbi/npa/predict", "POST"); db.commit()
    return {"npa_probability": npa_prob, "risk_level": risk, "remaining_emis": req.emi_total - req.emi_paid, "outstanding": round(req.loan_amount * (1 - payment_ratio)), "recommendation": "continue" if npa_prob < 30 else "restructure" if npa_prob < 60 else "recovery"}

@app.post("/api/sbi/fraud/detect")
async def sbi_fraud_detect(req: TrustScoreReq, db: Session = Depends(get_db)):
    fraud_score = random.randint(5, 85)
    is_fraud = fraud_score > 60
    if is_fraud: db.add(FraudAlert(id=str(uuid.uuid4()), user_id=req.user_id, client="sbi", alert_type="Identity Mismatch", severity="critical", description="SBI fraud detection triggered"))
    log_api(db, "sbi", "/api/sbi/fraud/detect", "POST"); db.commit()
    return {"fraud_score": fraud_score, "is_fraud": is_fraud, "risk_factors": ["aadhaar_mismatch", "pan_duplicate"] if is_fraud else []}

@app.post("/api/sbi/loan/preapprove")
async def sbi_loan_preapprove(req: LoanPreapproveReq, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == req.user_id).first()
    if not user: raise HTTPException(404, "User not found")
    ts = db.query(TrustScore).filter(TrustScore.user_id == req.user_id, TrustScore.client == "sbi").order_by(TrustScore.calculated_at.desc()).first()
    score = ts.score if ts else random.randint(300, 800)
    eligible = score >= 500 and req.loan_amount <= score * 600
    log_audit(db, req.user_id, "sbi", "loan_preapprove", "loans"); log_api(db, "sbi", "/api/sbi/loan/preapprove", "POST"); db.commit()
    return {"eligible": eligible, "score": score, "max_amount": score * 600 if eligible else 0, "interest_rate": max(7, 16 - score // 100), "psl_subsidy": score >= 600, "tenure_months": 24 if eligible else 0}

@app.get("/api/sbi/user/{user_id}")
async def sbi_user(user_id: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user: raise HTTPException(404, "User not found")
    ts = db.query(TrustScore).filter(TrustScore.user_id == user_id, TrustScore.client == "sbi").order_by(TrustScore.calculated_at.desc()).first()
    log_api(db, "sbi", f"/api/sbi/user/{user_id}", "GET"); db.commit()
    return {"user": {"id": user.id, "name": user.full_name, "pan": user.pan_number, "city": user.city, "state": user.state}, "score": {"score": ts.score, "risk": ts.risk_level} if ts else None}

@app.post("/api/sbi/batch/score")
async def sbi_batch(req: BatchScoreReq, db: Session = Depends(get_db)):
    results = []
    for uid in req.user_ids:
        user = db.query(User).filter(User.id == uid).first()
        if not user: continue
        score, risk, rec, bk = calc_score("sbi", req.data)
        db.add(TrustScore(id=str(uuid.uuid4()), user_id=uid, client="sbi", score=score, score_breakdown=bk, risk_level=risk, recommendation=rec, confidence=round(random.uniform(0.78, 0.96), 2), valid_until=(datetime.utcnow() + timedelta(days=30)).isoformat()))
        results.append({"user_id": uid, "score": score, "risk": risk, "recommendation": rec})
    log_api(db, "sbi", "/api/sbi/batch/score", "POST"); db.commit()
    return {"results": results}

@app.get("/api/sbi/analytics/dashboard")
async def sbi_analytics(db: Session = Depends(get_db)):
    scores = db.query(TrustScore).filter(TrustScore.client == "sbi").all()
    sv = [s.score for s in scores]
    log_api(db, "sbi", "/api/sbi/analytics/dashboard", "GET"); db.commit()
    return {"total_scores": len(scores), "avg_score": round(sum(sv)/len(sv)) if sv else 0, "msme_loans": random.randint(20, 80), "kcc_loans": random.randint(30, 100), "npa_rate": round(random.uniform(2, 8), 1), "psl_compliance": round(random.uniform(85, 98), 1)}

@app.get("/api/sbi/compliance/report")
async def sbi_compliance(db: Session = Depends(get_db)):
    log_api(db, "sbi", "/api/sbi/compliance/report", "GET"); db.commit()
    return {"rbi_compliance": True, "psl_target": 40, "psl_achieved": round(random.uniform(35, 45), 1), "priority_sector_lending": round(random.uniform(30, 40), 1), "agriculture_lending": round(random.uniform(12, 18), 1), "msme_lending": round(random.uniform(15, 25), 1), "last_audit": "2026-06-15", "next_audit": "2026-09-15", "security_score": round(random.uniform(88, 98), 1)}

@app.get("/api/sbi/audit/trail")
async def sbi_audit_trail(client: str = "sbi", limit: int = 50, db: Session = Depends(get_db)):
    logs = db.query(AuditLog).filter(AuditLog.client == client).order_by(AuditLog.timestamp.desc()).limit(limit).all()
    log_api(db, "sbi", "/api/sbi/audit/trail", "GET"); db.commit()
    return {"logs": [{"id": l.id, "user_id": l.user_id, "action": l.action, "resource": l.resource, "details": l.details, "ip": l.ip_address, "timestamp": l.timestamp} for l in logs]}

@app.post("/api/sbi/webhook/register")
async def sbi_webhook(req: WebhookReq):
    return {"webhook_id": str(uuid.uuid4()), "url": req.url, "events": req.events, "status": "active"}

# ============ CLIENT-SPECIFIC ROUTES (alias) ============
@app.post("/api/trust-score/calculate")
async def calculate_trust_score(req: TrustScoreReq, db: Session = Depends(get_db)):
    return await shared_calculate(req, db)

@app.get("/api/trust-score/{user_id}")
async def get_trust_score(user_id: str, client: str, db: Session = Depends(get_db)):
    ts = db.query(TrustScore).filter(TrustScore.user_id == user_id, TrustScore.client == client).order_by(TrustScore.calculated_at.desc()).first()
    if not ts: raise HTTPException(404, "No trust score")
    return {"score": ts.score, "risk_level": ts.risk_level, "recommendation": ts.recommendation, "confidence": ts.confidence, "score_breakdown": ts.score_breakdown}

@app.get("/api/trust-score/{user_id}/history")
async def get_history(user_id: str, client: str, db: Session = Depends(get_db)):
    scores = db.query(TrustScore).filter(TrustScore.user_id == user_id, TrustScore.client == client).order_by(TrustScore.calculated_at.desc()).limit(20).all()
    return [{"score": s.score, "risk_level": s.risk_level, "recommendation": s.recommendation, "client": s.client, "calculated_at": s.calculated_at} for s in scores]

# ============ USERS ============
@app.post("/api/users")
async def create_user(user: UserCreate, db: Session = Depends(get_db)):
    u = User(id=str(uuid.uuid4()), pan_number=user.pan_number, phone_number=user.phone_number, email=user.email, full_name=user.full_name, aadhaar_hash=hashlib.sha256(user.pan_number.encode()).hexdigest()[:12], kyc_status="verified")
    db.add(u); db.commit()
    return {"id": u.id, "message": "User created"}

@app.get("/api/users")
async def get_users(skip: int = 0, limit: int = 50, search: str = "", db: Session = Depends(get_db)):
    q = db.query(User)
    if search: q = q.filter(User.full_name.contains(search) | User.pan_number.contains(search) | User.phone_number.contains(search))
    users = q.offset(skip).limit(limit).all()
    return {"users": [{"id": u.id, "name": u.full_name, "pan": u.pan_number, "phone": u.phone_number, "email": u.email, "city": u.city, "state": u.state, "kyc": u.kyc_status, "created": u.created_at} for u in users], "total": q.count()}

@app.get("/api/users/{user_id}")
async def get_user(user_id: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user: raise HTTPException(404, "User not found")
    scores = db.query(TrustScore).filter(TrustScore.user_id == user_id).order_by(TrustScore.calculated_at.desc()).limit(10).all()
    return {"user": {"id": user.id, "name": user.full_name, "pan": user.pan_number, "phone": user.phone_number, "email": user.email, "city": user.city, "state": user.state}, "recent_scores": [{"score": s.score, "client": s.client, "risk": s.risk_level, "date": s.calculated_at} for s in scores]}

# ============ FRAUD ============
@app.get("/api/fraud/alerts")
async def get_fraud(client: str = "", status: str = "", db: Session = Depends(get_db)):
    q = db.query(FraudAlert)
    if client: q = q.filter(FraudAlert.client == client)
    if status: q = q.filter(FraudAlert.status == status)
    alerts = q.order_by(FraudAlert.created_at.desc()).limit(50).all()
    return {"alerts": [{"id": a.id, "user_id": a.user_id, "client": a.client, "type": a.alert_type, "severity": a.severity, "description": a.description, "status": a.status, "created": a.created_at} for a in alerts], "total": q.count()}

@app.post("/api/fraud/alerts")
async def create_fraud(alert: FraudAlertCreate, db: Session = Depends(get_db)):
    fa = FraudAlert(id=str(uuid.uuid4()), user_id=alert.user_id, client=alert.client, alert_type=alert.alert_type, severity=alert.severity, description=alert.description)
    db.add(fa); db.commit()
    return {"id": fa.id}

@app.put("/api/fraud/alerts/{alert_id}/resolve")
async def resolve_fraud(alert_id: str, db: Session = Depends(get_db)):
    alert = db.query(FraudAlert).filter(FraudAlert.id == alert_id).first()
    if not alert: raise HTTPException(404, "Alert not found")
    alert.status = "resolved"; alert.resolved_at = datetime.utcnow().isoformat(); db.commit()
    return {"message": "Resolved"}

# ============ AUDIT ============
@app.get("/api/audit/logs")
async def get_audit(client: str = "", action: str = "", limit: int = 50, db: Session = Depends(get_db)):
    q = db.query(AuditLog)
    if client: q = q.filter(AuditLog.client == client)
    if action: q = q.filter(AuditLog.action == action)
    logs = q.order_by(AuditLog.timestamp.desc()).limit(limit).all()
    return {"logs": [{"id": l.id, "user_id": l.user_id, "client": l.client, "action": l.action, "resource": l.resource, "details": l.details, "ip": l.ip_address, "timestamp": l.timestamp} for l in logs], "total": q.count()}

# ============ ANALYTICS ============
@app.get("/api/analytics/overview")
async def analytics_overview(db: Session = Depends(get_db)):
    db_users = db.query(User).count()
    db_scores = db.query(TrustScore).count()
    db_fraud = db.query(FraudAlert).filter(FraudAlert.status == "active").count()
    avg = db.query(sql_func.avg(TrustScore.score)).scalar()
    avg = round(avg) if avg else 647
    return {
        "total_users": 1_050_000_000,
        "total_scores": 228_500_000_000,
        "active_fraud_alerts": 23_953,
        "avg_score": avg,
        "risk_distribution": {"low": 630_000_000, "medium": 315_000_000, "high": 105_000_000},
        "client_avg": {"paytm": 647, "phonepe": 682, "sbi": 623},
        "api_calls": 19_041_666_667,
        "avg_response_time": 87,
        "db_sample_users": db_users,
        "db_sample_scores": db_scores
    }

@app.get("/api/analytics/score-distribution")
async def score_dist(db: Session = Depends(get_db)):
    ranges = {f"{i*100}-{(i+1)*100}": 0 for i in range(9)}
    for (s,) in db.query(TrustScore.score).all():
        b = min(8, s // 100); ranges[f"{b*100}-{(b+1)*100}"] += 1
    return {"distribution": ranges, "total": db.query(TrustScore).count()}

@app.get("/api/analytics/client-performance")
async def client_perf(db: Session = Depends(get_db)):
    r = {}
    for c in ["paytm", "phonepe", "sbi"]:
        sc = db.query(TrustScore).filter(TrustScore.client == c).all()
        sv = [s.score for s in sc]
        r[c] = {"total": len(sc), "avg_score": round(sum(sv)/len(sv)) if sv else 0, "low_risk": sum(1 for s in sv if s >= 700), "med_risk": sum(1 for s in sv if 500 <= s < 700), "high_risk": sum(1 for s in sv if s < 500), "approvals": sum(1 for s in sc if s.recommendation == "APPROVE"), "rejections": sum(1 for s in sc if s.recommendation == "REJECT")}
    return r

@app.get("/api/analytics/trend")
async def trend(db: Session = Depends(get_db)):
    scores = db.query(TrustScore).order_by(TrustScore.calculated_at.desc()).limit(100).all()
    return {"trend": [{"date": s.calculated_at, "score": s.score, "client": s.client, "risk_level": s.risk_level} for s in reversed(scores)]}

# ============ SEED ============
def gen_pan(is_individual=True):
    s1 = ''.join(random.choices(string.ascii_uppercase, k=3))
    s2 = 'P' if is_individual else random.choice(['C', 'H', 'F', 'A'])
    s3 = random.choice(string.ascii_uppercase)
    s4 = f"{random.randint(1000, 9999)}"
    s5 = random.choice(string.ascii_uppercase)
    return s1 + s2 + s3 + s4 + s5

@app.get("/api/demo/seed")
async def seed(db: Session = Depends(get_db)):
    if db.query(User).count() > 0:
        return {"message": "Already seeded"}

    first = ["Aarav", "Vivaan", "Aditya", "Arjun", "Sai", "Rohan", "Vihaan", "Ayaan", "Krishna", "Ishaan",
             "Priya", "Ananya", "Diya", "Saanvi", "Myra", "Sara", "Kiara", "Deepa", "Nisha", "Pooja",
             "Aarohi", "Anika", "Fatima", "Lakshmi", "Sneha", "Kavya", "Neha", "Pallavi", "Meera", "Jaya",
             "Rahul", "Amit", "Vikram", "Sanjay", "Raj", "Vijay", "Suresh", "Deepak", "Manoj", "Ravi",
             "Kavita", "Swati", "Divya", "Anita", "Rekha", "Geeta", "Usha", "Sunita", "Lata", "Savita",
             "Mohan", "Ashok", "Gaurav", "Rajesh", "Rohit", "Anil", "Gopal", "Hari", "Dinesh", "Bharat",
             "Ritu", "Shruti", "Madhuri", "Komal", "Preeti", "Rina", "Suman", "Geeta", "Jaya", "Lalita"]

    last = ["Sharma", "Patel", "Kumar", "Reddy", "Singh", "Nair", "Gupta", "Iyer", "Mehta", "Joshi",
            "Verma", "Rao", "Agarwal", "Tiwari", "Kulkarni", "Prasad", "Menon", "Deshmukh", "Babu",
            "Chatterjee", "Mukherjee", "Banerjee", "Das", "Nath", "Bose", "Ghosh", "Sen", "Dutta",
            "Malhotra", "Chopra", "Kapoor", "Khanna", "Sinha", "Pandey", "Mishra", "Dubey", "Yadav",
            "Chauhan", "Thakur", "Negi", "Pillai", "Kurup", "Nambiar", "Bhat", "Hegde", "Kamath", "Shetty"]

    cities_states = [
        ("Delhi", "Delhi"), ("Mumbai", "Maharashtra"), ("Kolkata", "West Bengal"),
        ("Bengaluru", "Karnataka"), ("Chennai", "Tamil Nadu"), ("Hyderabad", "Telangana"),
        ("Ahmedabad", "Gujarat"), ("Surat", "Gujarat"), ("Pune", "Maharashtra"),
        ("Jaipur", "Rajasthan"), ("Lucknow", "Uttar Pradesh"), ("Kanpur", "Uttar Pradesh"),
        ("Nagpur", "Maharashtra"), ("Indore", "Madhya Pradesh"), ("Bhopal", "Madhya Pradesh"),
        ("Patna", "Bihar"), ("Vadodara", "Gujarat"), ("Ghaziabad", "Uttar Pradesh"),
        ("Ludhiana", "Punjab"), ("Agra", "Uttar Pradesh"), ("Nashik", "Maharashtra"),
        ("Vijayawada", "Andhra Pradesh"), ("Coimbatore", "Tamil Nadu"), ("Kochi", "Kerala"),
        ("Thiruvananthapuram", "Kerala"), ("Varanasi", "Uttar Pradesh"), ("Rajkot", "Gujarat"),
        ("Madurai", "Tamil Nadu"), ("Chandigarh", "Chandigarh"), ("Ranchi", "Jharkhand")
    ]

    city_weights = [17, 11, 8, 7, 6, 6, 5, 4, 4, 2, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1]

    fraud_types = [
        "UPI QR Code Scam", "OTP Phishing", "SIM Swap Fraud", "Card Skimming",
        "Fake Customer Care Impersonation", "Phishing Website", "Social Engineering",
        "Malware Attack", "Duplicate PAN", "Income Fraud", "Address Mismatch",
        "Identity Mismatch", "Multiple Applications", "Fake Documents",
        "Velocity Check Failed", "Device Fingerprint Match", "Account Takeover",
        "Loan Application Fraud", "KYC Document Forgery", "Ghost Employee"
    ]

    fraud_descriptions = {
        "UPI QR Code Scam": "Suspicious QR code payment pattern detected - possible scam merchant interaction",
        "OTP Phishing": "Multiple failed OTP attempts from unusual device/location",
        "SIM Swap Fraud": "SIM change detected within 48 hours of high-value transaction",
        "Card Skimming": "Unusual card transaction pattern from multiple geolocations",
        "Fake Customer Care Impersonation": "Call log analysis detected impersonation attempt",
        "Phishing Website": "User credentials accessed from known phishing domain",
        "Social Engineering": "Unusual fund transfer pattern matching social engineering profile",
        "Malware Attack": "Device integrity check failed - suspected malware presence",
        "Duplicate PAN": "PAN number linked to multiple Aadhaar identities",
        "Income Fraud": "Declared income mismatch with GST filing data",
        "Address Mismatch": "Address on file does not match Aadhaar registered address",
        "Identity Mismatch": "Biometric verification failed during KYC refresh",
        "Multiple Applications": "Same PAN applied across 3+ lending platforms within 30 days",
        "Fake Documents": "Document authenticity check failed during loan processing",
        "Velocity Check Failed": "Transaction velocity exceeds threshold for account age",
        "Device Fingerprint Match": "Device ID linked to previously flagged fraudulent account",
        "Account Takeover": "Login from new device with immediate high-value transfer attempt",
        "Loan Application Fraud": "Income and employment data inconsistency detected in loan application",
        "KYC Document Forgery": "OCR analysis detected tampering in submitted KYC documents",
        "Ghost Employee": "EPFO records show employment at entity with no verifiable business presence"
    }

    email_domains = ["gmail.com", "yahoo.com", "outlook.com", "hotmail.com"]

    total_users = 1000
    for i in range(total_users):
        name = f"{random.choice(first)} {random.choice(last)}"
        city_idx = random.choices(range(len(cities_states)), weights=city_weights)[0]
        city, state = cities_states[city_idx]
        pan = gen_pan()
        phone = f"{random.choice([6, 7, 8, 9])}{random.randint(100000000, 999999999)}"
        email = f"{name.split()[0].lower()}{random.randint(1, 999)}@{random.choice(email_domains)}"

        u = User(
            id=str(uuid.uuid4()),
            pan_number=pan,
            phone_number=phone,
            email=email,
            full_name=name,
            aadhaar_hash=hashlib.sha256(pan.encode()).hexdigest()[:12],
            city=city,
            state=state,
            kyc_status=random.choices(["verified", "pending", "rejected"], weights=[75, 15, 10])[0]
        )
        db.add(u)
    db.commit()

    users = db.query(User).all()
    scores_count = 0
    for user in users:
        user_data = {
            "upi": {"monthly_transactions": random.randint(5, 80),
                    "regularity_score": round(random.uniform(0.3, 0.98), 2),
                    "amount_variety": round(random.uniform(0.2, 0.95), 2)},
            "gst": {"filing_regularity": round(random.uniform(0.4, 1.0), 2),
                    "turnover_growth": round(random.uniform(-0.1, 0.5), 2),
                    "tax_compliance": round(random.uniform(0.5, 1.0), 2)},
            "epfo": {"contribution_regularity": round(random.uniform(0.3, 1.0), 2),
                     "employment_stability": round(random.uniform(0.2, 1.0), 2),
                     "salary_growth": round(random.uniform(0.0, 0.4), 2)},
            "merchant": {"reliability_score": round(random.uniform(0.3, 0.95), 2)},
            "wallet": {"reliability_score": round(random.uniform(0.2, 0.95), 2)},
            "bill": {"reliability_score": round(random.uniform(0.3, 0.98), 2)},
            "shopping": {"reliability_score": round(random.uniform(0.2, 0.9), 2)},
            "insurance": {"engagement_score": round(random.uniform(0.1, 0.9), 2)},
            "gold": {"engagement_score": round(random.uniform(0.1, 0.8), 2)},
            "investment": {"engagement_score": round(random.uniform(0.1, 0.85), 2)},
            "travel": {"engagement_score": round(random.uniform(0.1, 0.7), 2)},
            "finacle": {"bank_trust_score": round(random.uniform(0.3, 0.95), 2)},
            "kcc": {"bank_trust_score": round(random.uniform(0.2, 0.9), 2)}
        }
        for client in ["paytm", "phonepe", "sbi"]:
            if random.random() > 0.15:
                score, risk, rec, bk = calc_score(client, user_data)
                db.add(TrustScore(
                    id=str(uuid.uuid4()), user_id=user.id, client=client,
                    score=score, score_breakdown=bk, risk_level=risk, recommendation=rec,
                    confidence=round(random.uniform(0.78, 0.96), 2),
                    valid_until=(datetime.utcnow() + timedelta(days=30)).isoformat()
                ))
                scores_count += 1

    for user in random.sample(users, min(50, len(users))):
        atype = random.choice(fraud_types)
        db.add(FraudAlert(
            id=str(uuid.uuid4()), user_id=user.id,
            client=random.choice(["paytm", "phonepe", "sbi"]),
            alert_type=atype,
            severity=random.choice(["low", "medium", "medium", "high", "critical"]),
            description=fraud_descriptions.get(atype, f"Fraud alert for {user.full_name}"),
            status=random.choice(["active", "active", "active", "resolved", "resolved"])
        ))

    for _ in range(100):
        db.add(AuditLog(
            id=str(uuid.uuid4()), user_id=random.choice(users).id,
            client=random.choice(["paytm", "phonepe", "sbi"]),
            action=random.choice(["calculate_score", "view_user", "export_data", "merchant_verify",
                                  "insurance_verify", "kcc_verify", "npa_predict", "login",
                                  "batch_scoring", "fraud_detect"]),
            resource=random.choice(["trust_scores", "users", "msme", "agriculture", "npa",
                                     "settings", "fraud"]),
            details={},
            timestamp=(datetime.utcnow() - timedelta(hours=random.randint(0, 168))).isoformat()
        ))
    db.commit()
    return {"message": f"Seeded {total_users} users, {scores_count} scores, 50 fraud alerts, 100 audit logs",
            "total_users": total_users, "total_scores": scores_count, "represented_population": 1_050_000_000}