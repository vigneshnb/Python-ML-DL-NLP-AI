# Online classifier — wraps the saved model + vectorizer from the build pipeline.
# The serve path never re-fits anything: it loads the exact artifacts that
# training saved, and cleans text with the same clean_text used in Stage 4.

import threading

import joblib
import numpy as np

from src.data.preprocess import clean_text
from src import config


class NewsClassifier:

    def __init__(self, model_path=config.MODEL_PATH, vectorizer_path=config.VECTORIZER_PATH):
        self.model = joblib.load(model_path)
        self.vectorizer = joblib.load(vectorizer_path)
        self.labels = [str(c) for c in self.model.classes_]
        # spaCy pipelines are not guaranteed thread-safe; the API, the RSS
        # poller and the replay simulator can all classify at the same time.
        self._lock = threading.Lock()

    def classify(self, headline="", body=""):
        """Classify one article. Headline + body are joined exactly as in
        process_dataset(), so features match what the model was trained on."""

        text = f"{headline or ''} {body or ''}".strip()

        with self._lock:
            cleaned = clean_text(text)

        X = self.vectorizer.transform([cleaned])

        # LinearSVC has no predict_proba; softmax over the decision scores
        # gives a relative "how sure" figure for display and ranking.
        scores = self.model.decision_function(X)[0]
        exp = np.exp(scores - scores.max())
        probs = exp / exp.sum()

        order = np.argsort(scores)[::-1]
        top, second = order[0], order[1]

        top_score = float(scores[top])
        margin = float(scores[top] - scores[second])

        # Low-certainty articles are still routed to their best category,
        # but also flagged for an editor to confirm.
        needs_review = (
            not cleaned.strip()
            or top_score < config.REVIEW_MIN_SCORE
            or margin < config.REVIEW_MIN_MARGIN
        )

        return {
            "category": self.labels[top],
            "confidence": round(float(probs[top]), 4),
            "score": round(top_score, 4),
            "margin": round(margin, 4),
            "needs_review": bool(needs_review),
            "alternatives": [
                {"category": self.labels[i], "confidence": round(float(probs[i]), 4)}
                for i in order[:3]
            ],
        }


_instance = None
_instance_lock = threading.Lock()


def get_classifier():
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = NewsClassifier()
        return _instance
