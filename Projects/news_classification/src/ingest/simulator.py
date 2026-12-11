# Live replay: streams articles from the Inshorts CSVs in data/raw one at a
# time, as if they were arriving from a wire service. Handy for demos and for
# watching the routing work without waiting for real feeds to update.

import glob
import random
import threading

import pandas as pd

from src import config
from src.routing.router import ingest_article


class ReplaySimulator:

    def __init__(self):
        self._stop = threading.Event()
        self._thread = None
        self._rows = None
        self.interval = 2.0
        self.sent = 0
        self.correct = 0

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def _load(self):
        if self._rows is None:
            files = glob.glob(f"{config.RAW_DIR}/inshort_news_data-*.csv")
            if not files:
                raise FileNotFoundError(f"No inshort_news_data-*.csv files in {config.RAW_DIR}")
            df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
            df = df.dropna(subset=["news_headline", "news_article"])
            self._rows = df[["news_headline", "news_article", "news_category"]].values.tolist()
        return self._rows

    def start(self, interval=2.0):
        self.interval = max(0.2, float(interval))
        if self.running:
            return
        self._load()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="replay", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        rows = self._load()
        while not self._stop.is_set():
            headline, body, true_cat = random.choice(rows)
            row, created = ingest_article(headline, body, source="Inshorts replay")
            if created:
                self.sent += 1
                self.correct += int(row["predicted_category"] == true_cat)
            self._stop.wait(self.interval)

    def status(self):
        return {
            "running": self.running,
            "interval": self.interval,
            "sent": self.sent,
            # Replay articles carry their true label, so we can show live accuracy.
            "live_accuracy": round(self.correct / self.sent, 4) if self.sent else None,
        }


simulator = ReplaySimulator()
