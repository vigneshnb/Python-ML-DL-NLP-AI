# News Classification — Newsroom Router web app

Incoming news is classified by the trained Linear SVM (TF-IDF features) and
automatically routed into its category feed: automobile, entertainment,
politics, science, sports, technology, world.

## Run

```
.venv\Scripts\activate
python run_app.py
```

Open http://127.0.0.1:8000 (interactive API docs: http://127.0.0.1:8000/docs).

The app uses the artifacts you trained in Stages 4–6:
`models/news_model.pkl` and `models/vectorizer.pkl`. Retrain, restart, and
the new model is live. No extra packages are needed beyond requirements.txt.

## How news arrives (all go through the same classify → route step)

| Way in | What it does |
|---|---|
| **RSS / Atom poller** | Starts with the app, polls every enabled feed every 5 min. Manage feeds in **Sources** (BBC feeds are preset; add any RSS URL). |
| **Webhook** `POST /api/news` | Any system can push `{"headline", "body", "source", "url"}`; the reply carries the routed category. |
| **Batch** `POST /api/news/batch` | `{"articles": [...]}` |
| **CSV import** | Button in the UI. Columns `headline`/`body` (or `news_headline`/`news_article`, `title`, `text`). |
| **Add news** form | Paste one article, preview the top‑3 categories, then route it. |
| **Live replay** | Streams articles from `data/raw` every 2 s to demo the live routing (these were seen in training, so their accuracy figure runs high). |
| `POST /predict` | The original Stage 9 endpoint — same contract, now also stored. |

Duplicate stories (same headline + text) are skipped, so re-polling a feed never double-routes.

## Routing & feeds

* Each article is stored in `data/news.db` (SQLite) with its category, confidence and top‑3 alternatives,
  and also appended to `data/feeds/<category>.csv` exactly as in Stage 9.
* **Needs review**: articles whose best SVM score is < 0 or whose top two categories are within 0.3
  are still routed, but also flagged. Editors can confirm or move them with **Route to**; the
  original prediction is kept (`predicted_category`) — useful labelled data for retraining (Stage 10).
* Read a category feed: `GET /api/feeds/sports`, or `GET /api/news?category=sports&q=cricket`.
* Export any feed as CSV from the sidebar or `GET /api/export.csv?category=world`.

## Settings (environment variables, see `src/config.py`)

`POLL_INTERVAL` (seconds, default 300), `AUTO_POLL` (1/0), `REVIEW_MIN_SCORE`, `REVIEW_MIN_MARGIN`,
`HOST`, `PORT`, `DB_PATH`.

## New code

```
run_app.py                  starts the web app (main.py is untouched)
src/config.py               settings
src/services/classifier.py  loads model + vectorizer, clean_text -> scores -> category
src/routing/router.py       ingest_article(): classify -> SQLite -> CSV feed
src/routing/news_store.py   SQLite news store
src/ingest/rss.py           RSS/Atom fetcher + background poller
src/ingest/simulator.py     live replay from data/raw
src/api/web.py              FastAPI app (UI + REST API)
src/api/static/             the web UI (index.html, app.css, app.js)
```

`src/api/app.py` (the Stage 9 minimal API) and `src/routing/store.py` are unchanged.
