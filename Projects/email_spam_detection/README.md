# Email Spam Detection

An end-to-end NLP project that classifies emails as **HAM** (legitimate) or **SPAM** (junk/phishing), serves the model through a FastAPI `/predict` endpoint, and provides **MailGuard**, a web app with an Inbox, a Spam/Quarantine folder and a monitoring dashboard.

- **Preprocessing:** lower-casing, URL and punctuation removal, stop-word removal and lemmatization with spaCy
- **Features:** `CountVectorizer` (Bag-of-Words, unigrams + bigrams, 5,000 features)
- **Model:** Multinomial Naive Bayes
- **Serving:** FastAPI + Uvicorn, SQLite mailbox, plain HTML/CSS/JS front end

---

## Architecture

```
Build (offline)   data/raw/email_spam.csv -> clean -> vectorize -> train -> models/
Serve (online)    email -> POST /predict -> clean -> vectorize -> model -> HAM / SPAM
                                                     HAM  -> Inbox
                                                     SPAM -> Quarantine -> dashboard
```

Both pipelines use the same `clean_text` and the saved vectorizer, so live emails are scored on exactly the features the model was trained on.

---

## Project structure

```
email_spam_detection/
├── data/
│   ├── raw/email_spam.csv            # labelled dataset (label, email_text)
│   ├── processed/cleaned_emails.csv  # dataset + clean_email column
│   ├── quarantine/quarantine.csv     # log of every email classified as spam
│   └── mailbox/mailbox.db            # web app mailbox (created on first run)
├── models/
│   ├── count_vectorizer.pkl
│   └── spam_model.pkl
├── src/
│   ├── api/app.py                    # FastAPI service: /predict + web app API
│   ├── data/                         # load_data, preprocess (spaCy), process_dataset
│   ├── features/vectorizer.py        # fits and saves the CountVectorizer
│   ├── models/                       # build_model, train, evaluate, predict (CLI)
│   ├── mail_store/db.py              # SQLite Inbox / Quarantine store
│   └── quarantine/store.py           # appends spam to quarantine.csv
├── webapp/                           # MailGuard UI (index.html, styles.css, app.js)
├── main.py                           # runs the preprocessing pipeline
└── requirements.txt
```

---

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
# source .venv/bin/activate       # macOS / Linux

pip install -r requirements.txt
python -m spacy download en_core_web_sm
```

---

## Build the model

Run every command from the project root.

```bash
python main.py                          # 1. clean the dataset -> data/processed/cleaned_emails.csv
python -m src.features.vectorizer       # 2. fit CountVectorizer -> models/count_vectorizer.pkl
python -m src.models.train              # 3. train Naive Bayes   -> models/spam_model.pkl
python -m src.models.evaluate           # 4. classification report + confusion matrix
python -m src.models.predict            # optional: classify emails interactively in the terminal
```

---

## Run the web app

```bash
uvicorn src.api.app:app --reload
```

| URL | What it is |
|---|---|
| http://127.0.0.1:8000/ | MailGuard web app |
| http://127.0.0.1:8000/docs | Interactive API docs (Swagger) |
| http://127.0.0.1:8000/health | Health check and model info |

> Start Uvicorn from the project root. The model, data and `webapp/` paths are relative to it.

### Features

- **Check email:** enter sender, subject and body, then click **Classify**. Shows HAM/SPAM with the model's confidence and routes the email to the Inbox or Quarantine. Untick *Deliver* to classify without storing.
- **Inbox:** emails predicted as HAM, with search, paging and a reading pane. **Report spam** moves a missed spam email to Quarantine.
- **Spam · Quarantine:** emails predicted as SPAM, held for review and never deleted. **Not spam · release to Inbox** corrects a false positive.
- **Dashboard:** emails processed, Inbox and Quarantine counts, spam rate, released false positives, reported missed spam, a daily HAM/SPAM chart and the latest quarantined emails.
- **Simulate incoming mail:** sends 5–50 random emails from `data/raw/email_spam.csv` through the model to fill the mailbox for demos.

Release and report actions are stored in the `feedback` column of `mailbox.db`, so they can be used as corrected labels when the model is retrained.

---

## API reference

### `POST /predict`

Request:

```json
{
  "text": "URGENT! You have won a guaranteed cash prize. Call now to claim.",
  "sender": "prizes@example.com",
  "subject": "You've been selected",
  "deliver": true
}
```

Only `text` is required. `sender` and `subject` default to empty, and `deliver` defaults to `true`.

Response:

```json
{ "label": "spam", "confidence": 0.9999, "id": 34, "folder": "spam" }
```

`id` and `folder` are returned only when `deliver` is `true`. Spam is also appended to `data/quarantine/quarantine.csv`.

### Web app endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/emails?folder=inbox\|spam&q=&limit=50&offset=0` | List a folder, with optional search |
| GET | `/api/emails/{id}` | Get one email and mark it as read |
| POST | `/api/emails/{id}/release` | Move from Quarantine to Inbox (false positive) |
| POST | `/api/emails/{id}/report-spam` | Move from Inbox to Quarantine (missed spam) |
| GET | `/api/stats` | Dashboard counts and daily totals |
| POST | `/api/simulate` | Body `{"count": 10}`: classify random dataset emails (1–50) |
| GET | `/health` | Service status, model type and classes |

CORS is enabled, so the API can also be called from a front end hosted on another origin. To host `webapp/` separately, set `window.API_BASE = "http://127.0.0.1:8000"` before `app.js` loads.

---

## Resetting the mailbox

Stop the server and delete `data/mailbox/mailbox.db`. It is recreated on the next start and re-imports the spam logged in `data/quarantine/quarantine.csv`.

---

## Tech stack

Python · pandas · scikit-learn · spaCy · joblib · FastAPI · Uvicorn · SQLite · HTML/CSS/JavaScript
