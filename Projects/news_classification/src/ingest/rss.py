# Automatic ingestion from RSS / Atom news feeds.
# A background thread polls every enabled source; each new item is sent
# through ingest_article(), so it is classified and routed the moment it lands.

import json
import os
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from src import config
from src.routing.router import ingest_article

DEFAULT_SOURCES = [
    {"name": "BBC News - World", "url": "https://feeds.bbci.co.uk/news/world/rss.xml", "enabled": True},
    {"name": "BBC News - Technology", "url": "https://feeds.bbci.co.uk/news/technology/rss.xml", "enabled": True},
    {"name": "BBC Sport", "url": "https://feeds.bbci.co.uk/sport/rss.xml", "enabled": True},
    {"name": "BBC News - Science", "url": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "enabled": True},
    {"name": "BBC News - Entertainment", "url": "https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml", "enabled": True},
    {"name": "The Hindu - National", "url": "https://www.thehindu.com/news/national/feeder/default.rss", "enabled": False},
]

ATOM = "{http://www.w3.org/2005/Atom}"
_lock = threading.Lock()


# ---------------------------------------------------------------- sources file

def load_sources():
    if not os.path.exists(config.SOURCES_PATH):
        save_sources([dict(s, id=i + 1) for i, s in enumerate(DEFAULT_SOURCES)])
    with open(config.SOURCES_PATH, encoding="utf-8") as f:
        return json.load(f)


def save_sources(sources):
    os.makedirs(os.path.dirname(config.SOURCES_PATH) or ".", exist_ok=True)
    with open(config.SOURCES_PATH, "w", encoding="utf-8") as f:
        json.dump(sources, f, indent=2)


def add_source(name, url, enabled=True):
    with _lock:
        sources = load_sources()
        new_id = max([s["id"] for s in sources] + [0]) + 1
        src = {"id": new_id, "name": name or url, "url": url, "enabled": enabled}
        sources.append(src)
        save_sources(sources)
        return src


def update_source(source_id, **changes):
    with _lock:
        sources = load_sources()
        for s in sources:
            if s["id"] == source_id:
                s.update({k: v for k, v in changes.items() if v is not None})
                save_sources(sources)
                return s
    return None


def remove_source(source_id):
    with _lock:
        sources = load_sources()
        kept = [s for s in sources if s["id"] != source_id]
        save_sources(kept)
        return len(kept) != len(sources)


# ---------------------------------------------------------------- feed parsing

def _text(el, *paths):
    for p in paths:
        found = el.find(p)
        if found is not None:
            if found.text and found.text.strip():
                return found.text.strip()
            if found.get("href"):
                return found.get("href")
    return ""


def _date(value):
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).astimezone(timezone.utc).isoformat(timespec="seconds")
    except Exception:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat(timespec="seconds")
        except Exception:
            return None


def fetch_feed(url):
    """Download and parse an RSS 2.0 or Atom feed into plain dicts."""
    req = urllib.request.Request(url, headers={"User-Agent": "NewsClassifier/1.0 (+rss reader)"})
    with urllib.request.urlopen(req, timeout=config.HTTP_TIMEOUT) as resp:
        root = ET.fromstring(resp.read())

    items = []
    for it in root.iter("item"):  # RSS 2.0
        items.append({
            "headline": _text(it, "title"),
            "body": _text(it, "description"),
            "url": _text(it, "link"),
            "published_at": _date(_text(it, "pubDate")),
        })
    for it in root.iter(f"{ATOM}entry"):  # Atom
        items.append({
            "headline": _text(it, f"{ATOM}title"),
            "body": _text(it, f"{ATOM}summary", f"{ATOM}content"),
            "url": _text(it, f"{ATOM}link"),
            "published_at": _date(_text(it, f"{ATOM}updated", f"{ATOM}published")),
        })
    return items


def poll_source(source):
    """Fetch one source and route every item not seen before."""
    started = time.time()
    created = 0
    try:
        items = fetch_feed(source["url"])
        for item in items:
            try:
                _, is_new = ingest_article(
                    item["headline"], item["body"], source=source["name"],
                    url=item["url"] or None, published_at=item["published_at"],
                )
                created += int(is_new)
            except ValueError:
                continue
        status = {"last_ok": True, "last_error": None, "last_items": len(items)}
    except Exception as exc:  # network down, bad XML, 404 ...
        status = {"last_ok": False, "last_error": f"{type(exc).__name__}: {exc}"[:300], "last_items": 0}

    status.update({
        "last_polled": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "last_new": created,
        "last_duration": round(time.time() - started, 2),
    })
    update_source(source["id"], **status)
    return status


def poll_all(only_enabled=True):
    results = {}
    for s in load_sources():
        if s.get("enabled") or not only_enabled:
            results[s["name"]] = poll_source(s)
    return results


# ---------------------------------------------------------------- background poller

class RSSPoller:

    def __init__(self, interval=config.POLL_INTERVAL):
        self.interval = interval
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self.next_poll_at = None

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="rss-poller", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def poll_now(self):
        self._wake.set()

    def _run(self):
        while not self._stop.is_set():
            poll_all()
            self.next_poll_at = time.time() + self.interval
            self._wake.wait(self.interval)
            self._wake.clear()
        self.next_poll_at = None

    def status(self):
        return {
            "running": self.running,
            "interval": self.interval,
            "next_poll_in": max(0, int(self.next_poll_at - time.time())) if self.next_poll_at and self.running else None,
        }


poller = RSSPoller()
