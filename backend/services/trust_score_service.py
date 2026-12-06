from datetime import datetime, timedelta
from typing import Dict, Tuple

class TrustScoreCalculator:
    """Core Trust Score algorithm - calculates 0-900 score based on data sources"""
    
    ALGORITHM_VERSION = "1.0.0"
    
    CLIENT_WEIGHTS = {
        "paytm": {
            "upi": 0.30,
            "merchant": 0.25,
            "wallet": 0.20,
            "bill": 0.15,
            "shopping": 0.10
        },
        "phonepe": {
            "upi": 0.35,
            "insurance": 0.25,
            "gold": 0.15,
            "investment": 0.15,
            "travel": 0.10
        },
        "sbi": {
            "upi": 0.25,
            "gst": 0.25,
            "epfo": 0.20,
            "finacle": 0.15,
            "kcc": 0.15
        }
    }
    
    RISK_THRESHOLDS = {
        "low": 700,
        "medium": 500,
        "high": 300,
        "critical": 0
    }
    
    def calculate(self, client: str, data: Dict) -> Tuple[int, str, Dict]:
        weights = self.CLIENT_WEIGHTS.get(client, {})
        score = 0
        breakdown = {}
        
        for source, weight in weights.items():
            source_score = self._calculate_source_score(source, data.get(source, {}))
            weighted_score = source_score * weight * 900
            breakdown[source] = round(weighted_score)
            score += weighted_score
        
        score = min(900, max(0, round(score)))
        risk_level = self._determine_risk_level(score)
        
        return score, risk_level, breakdown
    
    def _calculate_source_score(self, source: str, data: Dict) -> float:
        if source == "upi":
            return self._score_upi(data)
        elif source == "gst":
            return self._score_gst(data)
        elif source == "epfo":
            return self._score_epfo(data)
        elif source in ("merchant", "wallet", "bill", "shopping"):
            return self._score_paytm_data(data)
        elif source in ("insurance", "gold", "investment", "travel"):
            return self._score_phonepe_data(data)
        elif source in ("finacle", "kcc"):
            return self._score_sbi_data(data)
        return 0.5
    
    def _score_upi(self, data: Dict) -> float:
        if not data:
            return 0.3
        frequency = data.get("monthly_transactions", 0)
        consistency = data.get("regularity_score", 0.5)
        amount_variety = data.get("amount_variety", 0.5)
        score = min(1.0, (frequency / 50) * 0.4 + consistency * 0.3 + amount_variety * 0.3)
        return score
    
    def _score_gst(self, data: Dict) -> float:
        if not data:
            return 0.3
        filing_regularity = data.get("filing_regularity", 0.5)
        turnover_growth = data.get("turnover_growth", 0.5)
        tax_compliance = data.get("tax_compliance", 0.5)
        score = filing_regularity * 0.4 + turnover_growth * 0.3 + tax_compliance * 0.3
        return min(1.0, score)
    
    def _score_epfo(self, data: Dict) -> float:
        if not data:
            return 0.3
        contribution_regularity = data.get("contribution_regularity", 0.5)
        employment_stability = data.get("employment_stability", 0.5)
        salary_growth = data.get("salary_growth", 0.5)
        score = contribution_regularity * 0.4 + employment_stability * 0.35 + salary_growth * 0.25
        return min(1.0, score)
    
    def _score_paytm_data(self, data: Dict) -> float:
        if not data:
            return 0.5
        return min(1.0, data.get("reliability_score", 0.5))
    
    def _score_phonepe_data(self, data: Dict) -> float:
        if not data:
            return 0.5
        return min(1.0, data.get("engagement_score", 0.5))
    
    def _score_sbi_data(self, data: Dict) -> float:
        if not data:
            return 0.5
        return min(1.0, data.get("bank_trust_score", 0.5))
    
    def _determine_risk_level(self, score: int) -> str:
        if score >= self.RISK_THRESHOLDS["low"]:
            return "low"
        elif score >= self.RISK_THRESHOLDS["medium"]:
            return "medium"
        elif score >= self.RISK_THRESHOLDS["high"]:
            return "high"
        return "critical"