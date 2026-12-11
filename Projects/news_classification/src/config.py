# Central settings for the news web app. Every value can be overridden with
# an environment variable of the same name, e.g.  set POLL_INTERVAL=120

import os


def _env(name, default, cast=str):
    value = os.environ.get(name)
    return cast(value) if value not in (None, "") else default


# Saved artifacts from the build pipeline (Stages 4-6)
MODEL_PATH = _env("MODEL_PATH", "models/news_model.pkl")
VECTORIZER_PATH = _env("VECTORIZER_PATH", "models/vectorizer.pkl")

# Where routed articles live
DB_PATH = _env("DB_PATH", "data/news.db")          # SQLite store the web app reads
FEED_DIR = _env("FEED_DIR", "data/feeds")          # per-category CSV feeds (Stage 9)
SOURCES_PATH = _env("SOURCES_PATH", "data/sources.json")
RAW_DIR = _env("RAW_DIR", "data/raw")

# "Needs review" rule — an article is flagged when the model's best score is
# weak, or the top two categories are close.
REVIEW_MIN_SCORE = _env("REVIEW_MIN_SCORE", 0.0, float)
REVIEW_MIN_MARGIN = _env("REVIEW_MIN_MARGIN", 0.3, float)

# Automatic ingestion
POLL_INTERVAL = _env("POLL_INTERVAL", 300, int)    # seconds between RSS polls
AUTO_POLL = _env("AUTO_POLL", "1") == "1"           # start the RSS poller on boot
HTTP_TIMEOUT = _env("HTTP_TIMEOUT", 15, int)

HOST = _env("HOST", "127.0.0.1")
PORT = _env("PORT", 8000, int)
