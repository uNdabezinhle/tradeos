"""Strategy registry."""

from __future__ import annotations

from simplebot.strategies.base import Strategy
from simplebot.strategies.ml import MLStrategy
from simplebot.strategies.rsi import RSIStrategy
from simplebot.strategies.sma import SMAStrategy

STRATEGIES: dict[str, type[Strategy]] = {
    "SMA": SMAStrategy,
    "RSI": RSIStrategy,
    "ML": MLStrategy,
}


def build_strategy(name: str, **params) -> Strategy:
    try:
        cls = STRATEGIES[name.upper()]
    except KeyError as exc:
        raise ValueError(f"Unknown strategy {name!r}. Choose from {sorted(STRATEGIES)}") from exc
    return cls(**params)


__all__ = ["STRATEGIES", "MLStrategy", "RSIStrategy", "SMAStrategy", "Strategy", "build_strategy"]
