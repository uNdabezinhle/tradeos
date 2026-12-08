"""News sentiment with NLTK VADER, from Alpha Vantage's NEWS_SENTIMENT feed.

Optional extra: ``pip install nltk``. Sentiment from headlines is a weak,
noisy signal; use it as a filter or feature, never on its own.
"""

from __future__ import annotations

import logging
from datetime import datetime

import pandas as pd

log = logging.getLogger(__name__)

AV_URL = "https://www.alphavantage.co/query"


class SentimentAnalyzer:
    def __init__(self, api_key: str = "", session=None):
        self.api_key = api_key
        self._session = session
        self._vader = None

    @property
    def vader(self):
        if self._vader is None:
            import nltk
            from nltk.sentiment.vader import SentimentIntensityAnalyzer

            try:
                nltk.data.find("sentiment/vader_lexicon.zip")
            except LookupError:
                nltk.download("vader_lexicon", quiet=True)
            self._vader = SentimentIntensityAnalyzer()
        return self._vader

    def fetch_news(self, symbol: str, limit: int = 50) -> list[dict]:
        if not self.api_key:
            raise RuntimeError("ALPHA_VANTAGE_API_KEY is not set")
        import requests

        http = self._session or requests
        resp = http.get(
            AV_URL,
            params={"function": "NEWS_SENTIMENT", "tickers": symbol, "limit": limit, "apikey": self.api_key},
            timeout=20,
        )
        resp.raise_for_status()
        payload = resp.json()
        if "feed" not in payload:
            log.warning("No news feed for %s: %s", symbol, payload.get("Note") or payload)
            return []
        return payload["feed"]

    def score_articles(self, articles: list[dict]) -> pd.DataFrame:
        """Daily mean VADER compound score (-1 bearish .. +1 bullish)."""
        rows = []
        for a in articles:
            stamp = str(a.get("time_published", ""))[:8]
            try:
                day = datetime.strptime(stamp, "%Y%m%d").date()
            except ValueError:
                continue
            text = f"{a.get('title', '')} {a.get('summary', '')}".strip()
            if text:
                rows.append({"date": pd.Timestamp(day), "compound": self.vader.polarity_scores(text)["compound"]})
        if not rows:
            return pd.DataFrame(columns=["compound", "articles"])
        df = pd.DataFrame(rows)
        return df.groupby("date").agg(compound=("compound", "mean"), articles=("compound", "size"))

    def daily_sentiment(self, symbol: str) -> pd.DataFrame:
        return self.score_articles(self.fetch_news(symbol))

    @staticmethod
    def merge(prices: pd.DataFrame, sentiment: pd.DataFrame) -> pd.DataFrame:
        """Attach the PREVIOUS day's sentiment to each bar (no look-ahead);
        days without news get 0 (neutral)."""
        out = prices.copy()
        s = sentiment["compound"].copy()
        s.index = pd.to_datetime(s.index).normalize()
        day = out.index.normalize()
        out["sentiment"] = s.reindex(day - pd.Timedelta(days=1)).fillna(0.0).to_numpy()
        return out
