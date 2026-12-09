# Lifecycle stage 10 — Model Deployment (hand-off) + webapp backend
#
# /predict is the original Stage 10 endpoint and keeps its contract:
# POST {"text": "..."} -> {"label": "ham" | "spam", ...}
# The webapp is built on top of it: every prediction is routed to the
# Inbox (HAM) or Quarantine/Spam (SPAM) and the UI reads those folders.
#
# Run from the project root:
#     uvicorn src.api.app:app --reload
# Then open http://127.0.0.1:8000/  (UI)  or  http://127.0.0.1:8000/docs  (API)

import random
from typing import Optional

import joblib
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.data.load_data import load_data
from src.data.preprocess import clean_text
from src.mail_store import db
from src.quarantine.store import quarantine_email

app = FastAPI(title="Email Spam Detection", version="1.1")

# Lets a frontend hosted elsewhere (e.g. a dev server on another port) call the API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

model = joblib.load("models/spam_model.pkl")

vectorizer = joblib.load("models/count_vectorizer.pkl")

RAW_DATA = "data/raw/email_spam.csv"
_sample_pool = None

db.init_db()


class Email(BaseModel):
    text: str = Field(..., min_length=1)
    sender: Optional[str] = ""
    subject: Optional[str] = ""
    deliver: bool = True  # False = classify only, don't store in a folder


class SimulateRequest(BaseModel):
    count: int = Field(10, ge=1, le=50)


def classify(text):
    """Same path as training: clean_text -> saved vectorizer -> saved model."""
    X = vectorizer.transform([clean_text(text)])
    label = str(model.predict(X)[0])
    confidence = None
    if hasattr(model, "predict_proba"):
        probs = model.predict_proba(X)[0]
        confidence = float(probs[list(model.classes_).index(label)])
    return label, confidence


def route(text, label, confidence, sender="", subject=""):
    """HAM -> inbox, SPAM -> quarantine (CSV log from Stage 10 + mailbox DB)."""
    if label == "spam":
        quarantine_email(text, label)
    return db.add_email(text, label, confidence, sender or "", subject or "")


@app.post("/predict")
def predict(email: Email):

    label, confidence = classify(email.text)

    result = {"label": label, "confidence": confidence}

    if email.deliver:
        email_id, folder = route(email.text, label, confidence, email.sender, email.subject)
        result.update({"id": email_id, "folder": folder})

    return result


# ---------- Webapp API ----------

@app.get("/api/emails")
def list_emails(
    folder: str = Query("inbox", pattern="^(inbox|spam)$"),
    q: str = "",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    total, items = db.list_emails(folder, q.strip(), limit, offset)
    return {"folder": folder, "total": total, "items": items}


@app.get("/api/emails/{email_id}")
def get_email(email_id: int):
    email = db.get_email(email_id)
    if not email:
        raise HTTPException(404, "Email not found")
    return email


@app.post("/api/emails/{email_id}/release")
def release_email(email_id: int):
    """Quarantine -> Inbox. Marks the prediction as a false positive."""
    if not db.move_email(email_id, "inbox", "released"):
        raise HTTPException(404, "Email not found")
    return {"id": email_id, "folder": "inbox"}


@app.post("/api/emails/{email_id}/report-spam")
def report_spam(email_id: int):
    """Inbox -> Quarantine. Marks the prediction as missed spam."""
    if not db.move_email(email_id, "spam", "reported"):
        raise HTTPException(404, "Email not found")
    return {"id": email_id, "folder": "spam"}


@app.get("/api/stats")
def get_stats():
    return db.stats()


@app.post("/api/simulate")
def simulate(req: SimulateRequest):
    """Feed random emails from the raw dataset through the same prediction
    path, as if they had just arrived. Useful for demos and for filling the UI."""
    global _sample_pool
    if _sample_pool is None:
        df = load_data(RAW_DATA)
        _sample_pool = df["email_text"].dropna().astype(str).tolist()

    results = []
    for text in random.sample(_sample_pool, min(req.count, len(_sample_pool))):
        label, confidence = classify(text)
        email_id, folder = route(text, label, confidence, "dataset-sample")
        results.append({"id": email_id, "label": label, "confidence": confidence, "folder": folder})

    return {
        "processed": len(results),
        "spam": sum(r["label"] == "spam" for r in results),
        "ham": sum(r["label"] == "ham" for r in results),
        "items": results,
    }


@app.get("/health")
def health():
    return {"status": "ok", "model": type(model).__name__, "classes": [str(c) for c in model.classes_]}


# The UI. Mounted last so it never shadows the API routes above.
app.mount("/", StaticFiles(directory="webapp", html=True), name="webapp")
