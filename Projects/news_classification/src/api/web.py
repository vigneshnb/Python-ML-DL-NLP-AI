# News Classification web app — FastAPI backend + single-page UI.
#
#   python run_app.py         -> http://127.0.0.1:8000
#
# Incoming news (web form, webhook, CSV import, RSS poller, live replay) is
# classified by the saved Linear SVM and routed into its category feed.

import csv
import io
import os
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src import config
from src.ingest import rss
from src.ingest.simulator import simulator
from src.routing import news_store
from src.routing.router import ingest_article
from src.services.classifier import get_classifier

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")


@asynccontextmanager
async def lifespan(app):
    news_store.init_db()
    get_classifier()              # load model + spaCy once, at startup
    rss.load_sources()            # creates data/sources.json on first run
    if config.AUTO_POLL:
        rss.poller.start()
    yield
    rss.poller.stop()
    simulator.stop()


app = FastAPI(title="News Classification", version="1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ------------------------------------------------------------------ models

class Article(BaseModel):            # Stage 9 contract, unchanged
    text: str


class NewsIn(BaseModel):
    headline: str = ""
    body: str = Field("", description="Article text / summary")
    source: str = "api"
    url: Optional[str] = None
    published_at: Optional[str] = None


class BatchIn(BaseModel):
    articles: List[NewsIn]


class CsvIn(BaseModel):
    csv: str
    source: str = "csv import"


class CategoryIn(BaseModel):
    category: str


class SourceIn(BaseModel):
    name: str = ""
    url: str
    enabled: bool = True


class SourcePatch(BaseModel):
    name: Optional[str] = None
    url: Optional[str] = None
    enabled: Optional[bool] = None


class ReplayIn(BaseModel):
    interval: float = 2.0


# ------------------------------------------------------------------ pages

@app.get("/", include_in_schema=False)
def home():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/health")
def health():
    return {"status": "ok", "categories": get_classifier().labels}


# ------------------------------------------------------------------ classify

@app.post("/predict", tags=["classify"])
def predict(article: Article):
    """Original Stage 9 endpoint: classify text, route it, return the category."""
    try:
        row, created = ingest_article("", article.text, source="predict api")
    except ValueError as e:
        raise HTTPException(400, str(e))
    result = row if created else get_classifier().classify("", article.text)
    return {"category": result["category"], "confidence": result["confidence"], "routed": created}


@app.post("/api/classify", tags=["classify"])
def classify_only(item: NewsIn):
    """Preview a prediction without storing or routing anything."""
    if not (item.headline or item.body).strip():
        raise HTTPException(400, "Provide a headline or body.")
    return get_classifier().classify(item.headline, item.body)


@app.get("/api/categories", tags=["classify"])
def categories():
    return get_classifier().labels


# ------------------------------------------------------------------ receive news

@app.post("/api/news", tags=["ingest"], status_code=201)
def receive_news(item: NewsIn):
    """Webhook for any producer: classify the article and route it to its feed."""
    try:
        row, created = ingest_article(item.headline, item.body, item.source, item.url, item.published_at)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"created": created, "duplicate": not created, "article": row}


@app.post("/api/news/batch", tags=["ingest"])
def receive_batch(batch: BatchIn):
    return _ingest_many([a.model_dump() for a in batch.articles])


@app.post("/api/news/import-csv", tags=["ingest"])
def import_csv(payload: CsvIn):
    """CSV with headline/body columns. Accepts the Inshorts names too
    (news_headline, news_article) or a single text column."""
    reader = csv.DictReader(io.StringIO(payload.csv.lstrip("﻿")))
    if not reader.fieldnames:
        raise HTTPException(400, "The CSV has no header row.")
    cols = {c.lower().strip(): c for c in reader.fieldnames if c}

    def pick(*names):
        return next((cols[n] for n in names if n in cols), None)

    h_col = pick("headline", "news_headline", "title")
    b_col = pick("body", "news_article", "article", "text", "content", "description", "summary")
    u_col = pick("url", "link")
    if not h_col and not b_col:
        raise HTTPException(400, "Need a headline/title column or a body/article/text column.")

    items = [
        {
            "headline": (r.get(h_col) or "") if h_col else "",
            "body": (r.get(b_col) or "") if b_col else "",
            "url": (r.get(u_col) or None) if u_col else None,
            "source": payload.source,
        }
        for r in reader
    ]
    if len(items) > 5000:
        raise HTTPException(400, "Import up to 5,000 rows at a time.")
    return _ingest_many(items)


def _ingest_many(items):
    created, duplicates, errors, by_cat = 0, 0, 0, {}
    for it in items:
        try:
            row, ok = ingest_article(it.get("headline", ""), it.get("body", ""),
                                     it.get("source") or "batch", it.get("url"), it.get("published_at"))
        except ValueError:
            errors += 1
            continue
        if ok:
            created += 1
            by_cat[row["category"]] = by_cat.get(row["category"], 0) + 1
        else:
            duplicates += 1
    return {"received": len(items), "created": created, "duplicates": duplicates,
            "skipped": errors, "routed": by_cat}


# ------------------------------------------------------------------ feeds

@app.get("/api/news", tags=["feeds"])
def list_news(
    category: Optional[str] = None,
    q: Optional[str] = None,
    review: bool = False,
    since_id: Optional[int] = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    return news_store.list_articles(category, q, review, since_id, limit, offset)


@app.get("/api/feeds/{category}", tags=["feeds"])
def category_feed(category: str, limit: int = Query(50, ge=1, le=500), offset: int = 0):
    """One category's routed news list — what a section page or the
    recommendation layer reads."""
    if category not in get_classifier().labels:
        raise HTTPException(404, f"Unknown category '{category}'.")
    return news_store.list_articles(category=category, limit=limit, offset=offset)


@app.get("/api/news/{article_id}", tags=["feeds"])
def get_news(article_id: int):
    row = news_store.get_article(article_id)
    if not row:
        raise HTTPException(404, "Article not found.")
    return row


@app.patch("/api/news/{article_id}", tags=["feeds"])
def reroute(article_id: int, body: CategoryIn):
    """Editor override: move an article to another feed (or confirm it)."""
    if body.category not in get_classifier().labels:
        raise HTTPException(400, f"Unknown category '{body.category}'.")
    if not news_store.get_article(article_id):
        raise HTTPException(404, "Article not found.")
    return news_store.update_category(article_id, body.category)


@app.delete("/api/news/{article_id}", tags=["feeds"])
def delete_news(article_id: int):
    if not news_store.delete_article(article_id):
        raise HTTPException(404, "Article not found.")
    return {"deleted": article_id}


@app.get("/api/stats", tags=["feeds"])
def stats():
    s = news_store.stats()
    s["categories"] = get_classifier().labels
    s["poller"] = rss.poller.status()
    s["replay"] = simulator.status()
    return s


@app.get("/api/export.csv", tags=["feeds"])
def export_csv(category: Optional[str] = None):
    from fastapi.responses import StreamingResponse
    rows = news_store.list_articles(category=category, limit=100000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "received_at", "category", "predicted_category", "confidence",
                "needs_review", "source", "headline", "body", "url"])
    for r in rows:
        w.writerow([r["id"], r["received_at"], r["category"], r["predicted_category"],
                    r["confidence"], r["needs_review"], r["source"], r["headline"], r["body"], r["url"]])
    name = f"news_{category or 'all'}.csv"
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------ automatic sources

@app.get("/api/sources", tags=["sources"])
def list_sources():
    return {"sources": rss.load_sources(), "poller": rss.poller.status()}


@app.post("/api/sources", tags=["sources"], status_code=201)
def create_source(src: SourceIn):
    if not src.url.lower().startswith(("http://", "https://")):
        raise HTTPException(400, "Feed URL must start with http:// or https://")
    return rss.add_source(src.name, src.url, src.enabled)


@app.patch("/api/sources/{source_id}", tags=["sources"])
def patch_source(source_id: int, patch: SourcePatch):
    s = rss.update_source(source_id, **patch.model_dump())
    if not s:
        raise HTTPException(404, "Source not found.")
    return s


@app.delete("/api/sources/{source_id}", tags=["sources"])
def delete_source(source_id: int):
    if not rss.remove_source(source_id):
        raise HTTPException(404, "Source not found.")
    return {"deleted": source_id}


@app.post("/api/sources/{source_id}/poll", tags=["sources"])
def poll_one(source_id: int):
    src = next((s for s in rss.load_sources() if s["id"] == source_id), None)
    if not src:
        raise HTTPException(404, "Source not found.")
    return rss.poll_source(src)


@app.post("/api/poller/{action}", tags=["sources"])
def poller_control(action: str):
    if action == "start":
        rss.poller.start()
    elif action == "stop":
        rss.poller.stop()
    elif action == "poll-now":
        if rss.poller.running:
            rss.poller.poll_now()
        else:
            rss.poll_all()
    else:
        raise HTTPException(400, "action must be start, stop or poll-now")
    return rss.poller.status()


@app.post("/api/replay/start", tags=["sources"])
def replay_start(body: ReplayIn):
    try:
        simulator.start(body.interval)
    except FileNotFoundError as e:
        raise HTTPException(400, str(e))
    return simulator.status()


@app.post("/api/replay/stop", tags=["sources"])
def replay_stop():
    simulator.stop()
    return simulator.status()
