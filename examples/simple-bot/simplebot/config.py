"""Configuration loaded from environment variables (and an optional .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

try:  # python-dotenv is optional
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass


def _bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _list(name: str, default: str) -> list[str]:
    return [s.strip().upper() for s in os.environ.get(name, default).split(",") if s.strip()]


@dataclass(frozen=True)
class Settings:
    alpaca_api_key: str = field(default_factory=lambda: os.environ.get("ALPACA_API_KEY", ""))
    alpaca_secret_key: str = field(default_factory=lambda: os.environ.get("ALPACA_SECRET_KEY", ""))
    # Paper trading unless BOTH flags below are set — see bot.py
    alpaca_paper: bool = field(default_factory=lambda: _bool("ALPACA_PAPER", True))
    allow_live_trading: bool = field(default_factory=lambda: _bool("ALLOW_LIVE_TRADING", False))

    alpha_vantage_api_key: str = field(
        default_factory=lambda: os.environ.get("ALPHA_VANTAGE_API_KEY", "")
    )

    symbols: list[str] = field(default_factory=lambda: _list("SYMBOLS", "AAPL,MSFT,GOOGL"))
    timeframe: str = field(default_factory=lambda: os.environ.get("TIMEFRAME", "1d"))
    strategy: str = field(default_factory=lambda: os.environ.get("STRATEGY", "SMA").upper())

    log_dir: str = field(default_factory=lambda: os.environ.get("LOG_DIR", "logs"))
    model_dir: str = field(default_factory=lambda: os.environ.get("MODEL_DIR", "models"))

    @property
    def live(self) -> bool:
        """True only when live trading has been explicitly and doubly enabled."""
        return (not self.alpaca_paper) and self.allow_live_trading


def get_settings() -> Settings:
    return Settings()
