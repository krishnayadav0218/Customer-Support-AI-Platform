"""
AI classification engine for incoming support tickets.
Same logic as the frontend prototype, ported to Python so every ingested
ticket (no matter which source it came from) gets classified the same way.

Swap-in path to upgrade later:
  TF-IDF + keyword scoring (this file)  ->  scikit-learn TfidfVectorizer + LogisticRegression
  ->  sentence-transformers embeddings + a small classifier head
  ->  LLM API call (e.g. Claude) for category/sentiment/priority in one shot
"""
import random
import re

CATEGORY_KEYWORDS = {
    "Payment": [("deducted", 4), ("payment failed", 4), ("charged twice", 4), ("double charged", 4),
                ("gateway", 3), ("debited", 3), ("transaction failed", 4), ("payment", 2), ("charge", 2), ("amount deducted", 4)],
    "Refund": [("refund", 4), ("money back", 3), ("reimburse", 3), ("refund status", 4), ("cash back", 2), ("return my money", 4)],
    "Delivery": [("not delivered", 4), ("late delivery", 3), ("courier", 3), ("tracking", 2), ("out for delivery", 2),
                 ("shipment", 2), ("package", 2), ("delivery", 2), ("wrong address", 3)],
    "Account": [("login", 3), ("password", 3), ("otp", 3), ("locked out", 4), ("verify my account", 4),
                ("sign in", 3), ("2fa", 3), ("account", 2), ("profile", 1)],
    "Technical": [("app crash", 4), ("crashing", 4), ("not working", 3), ("bug", 3), ("error", 2), ("glitch", 3),
                  ("freezes", 3), ("server error", 4), ("404", 3), ("loading forever", 3)],
    "Product": [("defective", 4), ("damaged", 4), ("wrong item", 4), ("broken", 3), ("poor quality", 3),
                ("size issue", 2), ("missing parts", 3), ("item received", 2)],
    "Complaint": [("worst service", 5), ("disappointed", 3), ("unacceptable", 4), ("rude", 3), ("never again", 4),
                  ("escalate", 3), ("consumer court", 5), ("complaint", 2)],
}
DEPARTMENT_MAP = {
    "Payment": "Finance", "Refund": "Finance", "Delivery": "Logistics", "Account": "Tech Support",
    "Technical": "Tech Support", "Product": "Quality & Fulfillment", "Complaint": "Customer Relations",
    "General Inquiry": "Customer Relations",
}
NEGATIVE_WORDS = ["worst", "terrible", "awful", "unacceptable", "disappointed", "frustrated", "furious",
                  "angry", "scam", "fraud", "never again", "rude", "useless", "pathetic", "horrible", "disgusted"]
POSITIVE_WORDS = ["thanks", "thank you", "great", "appreciate", "good", "happy", "excellent", "resolved", "helpful"]
VERY_NEGATIVE_WORDS = ["scam", "fraud", "legal action", "consumer court", "worst service", "never again", "disgusted"]
URGENCY_WORDS = ["urgent", "asap", "immediately", "right now", "emergency", "critical"]

RESPONSE_TEMPLATES = {
    "Payment": "We've received your payment-related report. Our finance team is verifying the transaction against the payment gateway logs and will confirm the status within 24 hours.",
    "Refund": "Your refund request has been logged. We're validating it against the original transaction and will process eligible refunds within 5-7 business days.",
    "Delivery": "We're sorry for the delivery trouble. We've pinged the courier partner for the latest scan location and will share a revised estimate shortly.",
    "Account": "We understand account access issues are urgent. We've flagged this for identity verification and will assist promptly.",
    "Technical": "Thanks for flagging this. Our engineering team has been notified and is reproducing the issue on their end.",
    "Product": "We're sorry the item didn't meet expectations. We've started a quality review and will arrange a replacement or refund.",
    "Complaint": "We're sorry your experience fell short of what we aim for. This has been escalated to a senior support lead.",
    "General Inquiry": "Thanks for reaching out. We're reviewing your message and will get back to you shortly.",
}


def classify_category(text: str):
    lower = text.lower()
    scores = {}
    for cat, kws in CATEGORY_KEYWORDS.items():
        s = 0
        for kw, w in kws:
            if kw in lower:
                s += w
        scores[cat] = s
    ranked = sorted(scores.items(), key=lambda x: -x[1])
    category = ranked[0][0] if ranked[0][1] > 0 else "General Inquiry"
    return category, scores


def analyze_sentiment(text: str):
    lower = text.lower()
    score = 0
    for w in POSITIVE_WORDS:
        if w in lower:
            score += 1
    for w in NEGATIVE_WORDS:
        if w in lower:
            score -= 1
    for w in VERY_NEGATIVE_WORDS:
        if w in lower:
            score -= 2
    if text.count("!") >= 2:
        score -= 1
    if score <= -3:
        bucket = "Very Negative"
    elif score < 0:
        bucket = "Negative"
    elif score > 0:
        bucket = "Positive"
    else:
        bucket = "Neutral"
    return score, bucket


def detect_priority(category: str, sentiment_bucket: str, text: str) -> str:
    lower = text.lower()
    s = 0
    if category in ("Payment", "Refund"):
        s += 2
    if category == "Complaint":
        s += 2
    if sentiment_bucket == "Very Negative":
        s += 3
    elif sentiment_bucket == "Negative":
        s += 1
    for w in URGENCY_WORDS:
        if w in lower:
            s += 2
    if re.search(r"(₹|\$|rs\.?)\s?[\d,]{3,}", text, re.I):
        s += 2
    if re.search(r"refund|deducted|charged", lower) and re.search(r"not|never|didn'?t", lower):
        s += 1
    if s >= 7:
        return "CRITICAL"
    if s >= 4:
        return "HIGH"
    if s >= 2:
        return "MEDIUM"
    return "LOW"


def predict_sla(priority: str, queue_load: int = 0) -> int:
    base = {"CRITICAL": 88, "HIGH": 66, "MEDIUM": 40, "LOW": 14}[priority]
    jitter = round((random.random() - 0.5) * 16)
    load_bump = min(10, round(queue_load * 1.5))
    return max(2, min(98, base + jitter + load_bump))


def suggested_response(category: str, sentiment_bucket: str) -> str:
    opener = ""
    if sentiment_bucket == "Very Negative":
        opener = "We sincerely apologize for the trouble this has caused — "
    elif sentiment_bucket == "Negative":
        opener = "Sorry for the inconvenience — "
    return opener + RESPONSE_TEMPLATES.get(category, RESPONSE_TEMPLATES["General Inquiry"])


def run_classifier(text: str, queue_load: int = 0) -> dict:
    category, scores = classify_category(text)
    sentiment_score, sentiment_bucket = analyze_sentiment(text)
    priority = detect_priority(category, sentiment_bucket, text)
    sla_risk = predict_sla(priority, queue_load)
    department = DEPARTMENT_MAP[category]
    response = suggested_response(category, sentiment_bucket)
    return {
        "category": category, "scores": scores,
        "sentiment": sentiment_bucket, "sentiment_score": sentiment_score,
        "priority": priority, "sla_risk": sla_risk,
        "department": department, "suggested_response": response,
    }
