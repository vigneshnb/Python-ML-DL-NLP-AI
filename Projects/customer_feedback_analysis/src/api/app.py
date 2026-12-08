# Lifecycle stage 9 — Model Deployment, now firing the business outcome
"""Customer Feedback Analyzer — web app + REST API.

Run from the project root:
    uvicorn src.api.app:app --reload
Then open http://127.0.0.1:8000  (API docs at /docs)
"""
import logging
from typing import Literal, Optional

import joblib
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.utils.config import PROJECT_ROOT, save_env_value
from src.data.preprocess import clean_text
from src.alerts import telegram_alert
from src.api import storage

log = logging.getLogger("feedback")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

MODELS_DIR = PROJECT_ROOT / "models"
STATIC_DIR = PROJECT_ROOT / "static"

model = joblib.load(MODELS_DIR / "sentiment_model.pkl")
vectorizer = joblib.load(MODELS_DIR / "tfidf_vectorizer.pkl")

app = FastAPI(title="Customer Feedback Analyzer", version="1.0")
storage.init_db()


# ---------- prediction ----------
def classify(text: str) -> dict:
    """Clean exactly as in training -> TF-IDF -> Logistic Regression."""
    X = vectorizer.transform([clean_text(text)])
    sentiment = str(model.predict(X)[0])
    probs = {}
    if hasattr(model, "predict_proba"):
        probs = {str(c): round(float(p), 4) for c, p in zip(model.classes_, model.predict_proba(X)[0])}
    return {"sentiment": sentiment, "confidence": probs.get(sentiment), "probabilities": probs}


def _alert_job(feedback_id: int, text: str, customer: str, product: str,
               rating: Optional[int], confidence: Optional[float]):
    try:
        telegram_alert.send_negative_alert(text, customer=customer, product=product, rating=rating,
                                           confidence=confidence, review_id=feedback_id)
        storage.set_alert_status(feedback_id, "sent")
        log.info("Telegram alert sent for feedback #%s", feedback_id)
    except Exception as exc:  # never let an alert failure break the request
        storage.set_alert_status(feedback_id, "failed", str(exc))
        log.warning("Telegram alert failed for feedback #%s: %s", feedback_id, exc)


# ---------- schemas ----------
class Review(BaseModel):
    text: str = Field(..., min_length=1)


class FeedbackIn(BaseModel):
    customer_name: str = Field("", max_length=100)
    email: str = Field("", max_length=200)
    product: str = Field("", max_length=200)
    rating: Optional[int] = Field(None, ge=1, le=5)
    review: str = Field(..., min_length=3, max_length=5000)


# ---------- API ----------
@app.post("/predict", tags=["model"])
def predict(review: Review, background: BackgroundTasks):
    """Original Phase 12/13 endpoint: classify text, alert the owner on negatives."""
    result = classify(review.text)
    if result["sentiment"] == "negative":
        fid = storage.insert_feedback(customer_name="API", email="", product="", rating=None,
                                      review=review.text, sentiment="negative",
                                      confidence=result["confidence"], alert_status="pending")
        background.add_task(_alert_job, fid, review.text, "", "", None, result["confidence"])
    return {"sentiment": result["sentiment"]}


@app.post("/api/feedback", tags=["feedback"])
def submit_feedback(fb: FeedbackIn, background: BackgroundTasks):
    """Collect a review from the web form, predict its sentiment, store it,
    and (if negative) message the business owner on Telegram."""
    text = fb.review.strip()
    if not text:
        raise HTTPException(422, "Review text is empty")
    result = classify(text)
    is_negative = result["sentiment"] == "negative"
    fid = storage.insert_feedback(
        customer_name=fb.customer_name.strip(), email=fb.email.strip(),
        product=fb.product.strip(), rating=fb.rating, review=text,
        sentiment=result["sentiment"], confidence=result["confidence"],
        alert_status="pending" if is_negative else "not_needed",
    )
    if is_negative:
        background.add_task(_alert_job, fid, text, fb.customer_name.strip(),
                            fb.product.strip(), fb.rating, result["confidence"])
    return {"id": fid, **result, "alert_status": "pending" if is_negative else "not_needed"}


@app.get("/api/feedback", tags=["feedback"])
def list_feedback(limit: int = Query(50, ge=1, le=500),
                  sentiment: Optional[Literal["positive", "neutral", "negative"]] = None):
    return storage.list_feedback(limit, sentiment)


@app.get("/api/feedback/{feedback_id}", tags=["feedback"])
def get_feedback(feedback_id: int):
    row = storage.get_feedback(feedback_id)
    if not row:
        raise HTTPException(404, "Not found")
    return row


@app.get("/api/stats", tags=["feedback"])
def stats():
    return storage.stats()


@app.get("/api/telegram/status", tags=["telegram"])
def telegram_status():
    return telegram_alert.is_configured()


@app.post("/api/telegram/connect", tags=["telegram"])
def telegram_connect():
    """Find the chat that last messaged the bot and save its id to .env."""
    try:
        found = telegram_alert.discover_chat_id()
    except Exception as exc:
        raise HTTPException(502, str(exc))
    if not found:
        raise HTTPException(404, "No messages found. Open your bot in Telegram, press Start "
                                 "or send any message, then try again.")
    save_env_value("TELEGRAM_CHAT_ID", found["chat_id"])
    try:
        telegram_alert.send_message("✅ Customer Feedback Analyzer is connected. "
                                    "You'll get a message here for every negative review.")
    except Exception as exc:
        raise HTTPException(502, f"Saved chat id but test message failed: {exc}")
    return {"connected": True, **found}


@app.post("/api/telegram/test", tags=["telegram"])
def telegram_test():
    try:
        telegram_alert.send_negative_alert("This is a test alert — everything is working.",
                                           customer="Test", product="Demo", rating=1, confidence=0.99)
    except Exception as exc:
        raise HTTPException(502, str(exc))
    return {"sent": True}


# ---------- frontend ----------
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")
