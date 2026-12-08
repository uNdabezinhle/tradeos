"""EDUCATIONAL machine-learning strategy (random forest, next-bar direction).

Read this before trusting it:
  * Daily price direction is close to a coin flip. A model that scores 52-55 %
    on its training years usually scores ~50 % on the next ones.
  * This class trains on the first ``train_fraction`` of the data and only
    emits signals on the rest, so a backtest shows *out-of-sample* results.
    The original tutorial version trained and predicted on the same rows,
    which makes any backtest look far better than reality.
  * The TRADΞOS platform deliberately does not ship "AI" strategies
    (docs/02-PRODUCT-BACKLOG.md, Deferred). This lives in examples/ only.
"""

from __future__ import annotations

import logging
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import StandardScaler

from simplebot.indicators import add_indicators
from simplebot.strategies.base import Strategy

log = logging.getLogger(__name__)


class MLStrategy(Strategy):
    name = "ML"

    def __init__(
        self,
        model_path: str | Path = "models/rf_model.joblib",
        retrain: bool = False,
        prediction_threshold: float = 0.55,
        train_fraction: float = 0.6,
        n_estimators: int = 200,
        max_depth: int = 5,
        random_state: int = 42,
    ):
        if not 0.5 < prediction_threshold < 1.0:
            raise ValueError("prediction_threshold must be between 0.5 and 1.0")
        if not 0.2 <= train_fraction < 1.0:
            raise ValueError("train_fraction must be in [0.2, 1.0)")
        self.model_path = Path(model_path)
        self.retrain = retrain
        self.prediction_threshold = prediction_threshold
        self.train_fraction = train_fraction
        self.n_estimators = n_estimators
        self.max_depth = max_depth
        self.random_state = random_state
        self._bundle: dict | None = None
        self.train_end: pd.Timestamp | None = None
        self.train_accuracy: float | None = None
        self.test_accuracy: float | None = None

    @property
    def warmup(self) -> int:
        return 60

    # ------------------------------------------------------------------ features
    @staticmethod
    def build_features(data: pd.DataFrame) -> pd.DataFrame:
        """Scale-free features using only information available at each close."""
        df = add_indicators(data)
        close = df["close"]
        feats = pd.DataFrame(index=df.index)
        for n in (1, 2, 5, 10, 20):
            feats[f"ret_{n}"] = close.pct_change(n)
        feats["vol_20"] = close.pct_change().rolling(20).std()
        vol_mean = df["volume"].rolling(20).mean()
        vol_std = df["volume"].rolling(20).std()
        # Flat volume (std 0) -> z-score 0 rather than NaN wiping the row
        feats["volume_z"] = ((df["volume"] - vol_mean) / vol_std.replace(0, np.nan)).where(
            vol_std != 0, 0.0
        ).where(vol_std.notna())
        feats["dist_sma_20"] = close / df["sma_20"] - 1
        feats["dist_sma_50"] = close / df["sma_50"] - 1
        feats["rsi_14"] = df["rsi_14"] / 100
        feats["macd_hist"] = df["macd_hist"] / close
        band = (df["bollinger_upper"] - df["bollinger_lower"]).replace(0, np.nan)
        feats["bb_pos"] = (close - df["bollinger_lower"]) / band
        feats["atr_pct"] = df["atr_14"] / close
        return feats.replace([np.inf, -np.inf], np.nan)

    @staticmethod
    def build_target(data: pd.DataFrame) -> pd.Series:
        """1 if the NEXT close is higher than this one. Last row is unknown (NaN)."""
        nxt = data["close"].shift(-1)
        return (nxt > data["close"]).astype(float).where(nxt.notna())

    # ------------------------------------------------------------------ model io
    def _load(self) -> bool:
        if self.retrain or not self.model_path.exists():
            return False
        self._bundle = joblib.load(self.model_path)
        self.train_end = self._bundle.get("train_end")
        log.info("Loaded model from %s (trained to %s)", self.model_path, self.train_end)
        return True

    def train(self, data: pd.DataFrame) -> None:
        feats = self.build_features(data)
        target = self.build_target(data)
        frame = feats.join(target.rename("target")).dropna()
        if len(frame) < 100:
            raise ValueError(f"Need at least 100 clean rows to train, got {len(frame)}")

        split = int(len(frame) * self.train_fraction)
        train, test = frame.iloc[:split], frame.iloc[split:]
        cols = list(feats.columns)

        scaler = StandardScaler().fit(train[cols])
        model = RandomForestClassifier(
            n_estimators=self.n_estimators,
            max_depth=self.max_depth,
            min_samples_leaf=20,
            random_state=self.random_state,
            n_jobs=-1,
        ).fit(scaler.transform(train[cols]), train["target"].astype(int))

        self.train_accuracy = float(model.score(scaler.transform(train[cols]), train["target"]))
        if len(test):
            self.test_accuracy = float(model.score(scaler.transform(test[cols]), test["target"]))
        self.train_end = train.index[-1]
        self._bundle = {
            "model": model,
            "scaler": scaler,
            "features": cols,
            "train_end": self.train_end,
        }
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self._bundle, self.model_path)
        log.info(
            "Trained to %s | in-sample acc %.3f | out-of-sample acc %s",
            self.train_end.date(),
            self.train_accuracy,
            f"{self.test_accuracy:.3f}" if self.test_accuracy is not None else "n/a",
        )

    # ------------------------------------------------------------------ signals
    def predict_proba(self, data: pd.DataFrame) -> pd.Series:
        """Probability that the next bar closes higher (NaN where features are missing)."""
        if self._bundle is None and not self._load():
            self.train(data)
        assert self._bundle is not None
        feats = self.build_features(data)[self._bundle["features"]]
        valid = feats.dropna()
        proba = pd.Series(np.nan, index=data.index)
        if len(valid):
            x = self._bundle["scaler"].transform(valid)
            proba.loc[valid.index] = self._bundle["model"].predict_proba(x)[:, 1]
        return proba

    def generate_signals(self, data: pd.DataFrame) -> pd.DataFrame:
        out = data.copy()
        proba = self.predict_proba(out)
        # Never trade on rows the model was trained on
        if self.train_end is not None:
            proba[proba.index <= self.train_end] = np.nan
        out["proba_up"] = proba
        entries = proba > self.prediction_threshold
        exits = proba < (1 - self.prediction_threshold)
        out["signal"] = self.hold_between(entries, exits)
        return out
