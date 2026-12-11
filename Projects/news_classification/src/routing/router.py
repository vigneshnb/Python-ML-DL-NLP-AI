# The single entry point every news source goes through:
#   receive -> classify -> route to category feed -> store
# The web form, the /api/news webhook, CSV import, the RSS poller and the
# replay simulator all call ingest_article(), so routing is identical for all.

import html
import re

from src.services.classifier import get_classifier
from src.routing import news_store
from src.routing.store import route_article

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def clean_markup(text):
    """Strip HTML tags/entities that RSS descriptions often carry."""
    text = html.unescape(_TAG_RE.sub(" ", text or ""))
    return _WS_RE.sub(" ", text).strip()


def ingest_article(headline, body="", source="manual", url=None, published_at=None):
    """Classify and route one incoming article.

    Returns (article_row, created). created is False when the story was a
    duplicate of one already routed — it is not classified or stored twice."""

    headline = clean_markup(headline)
    body = clean_markup(body)

    if not headline and not body:
        raise ValueError("An article needs a headline or body text.")

    # Classify on exactly the text received (no synthetic headline added).
    model_text = (headline, body)

    if not headline:
        headline = body[:120] + ("…" if len(body) > 120 else "")

    if news_store.exists(headline, body):
        return None, False

    result = get_classifier().classify(*model_text)

    row = news_store.add_article(headline, body, source, url, published_at, result)
    if row is None:  # lost a race with an identical article
        return None, False

    # Keep the Stage 9 per-category CSV feeds in step with the database,
    # so anything already reading data/feeds/<category>.csv keeps working.
    route_article(f"{headline} {body}".strip(), result["category"])

    return row, True
