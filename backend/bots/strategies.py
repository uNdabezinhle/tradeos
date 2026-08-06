"""
Pluggable strategies as pure functions over candles (ADR extension point #2).

Identical code path for live evaluation and backtest (FR-071).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Any

from bots.risk import Intent, Signal


class Candle:
    __slots__ = ("open", "high", "low", "close", "volume", "ts")

    def __init__(
        self,
        open: Decimal,
        high: Decimal,
        low: Decimal,
        close: Decimal,
        volume: Decimal,
        ts: int,
    ):
        self.open = open
        self.high = high
        self.low = low
        self.close = close
        self.volume = volume
        self.ts = ts


class Strategy(ABC):
    key: str
    display_name: str
    param_schema: dict[str, Any]

    @abstractmethod
    def evaluate(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        ...

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        """Server-side validation; raise ValueError on invalid params."""
        cleaned: dict[str, Any] = {}
        for name, spec in self.param_schema.items():
            raw = params.get(name, spec.get("default"))
            if raw is None:
                raise ValueError(f"Missing parameter: {name}")
            if spec.get("type") == "int":
                val = int(raw)
            elif spec.get("type") == "float":
                val = float(raw)
            else:
                val = raw
            if "min" in spec and val < spec["min"]:
                raise ValueError(f"{name} must be >= {spec['min']}")
            if "max" in spec and val > spec["max"]:
                raise ValueError(f"{name} must be <= {spec['max']}")
            cleaned[name] = val
        return cleaned


def _sma(values: list[Decimal], period: int) -> Decimal | None:
    if len(values) < period:
        return None
    window = values[-period:]
    return sum(window, Decimal("0")) / Decimal(period)


class SmaCrossoverStrategy(Strategy):
    key = "sma_crossover"
    display_name = "SMA Crossover"
    param_schema = {
        "fast_period": {"type": "int", "default": 50, "min": 2, "max": 200},
        "slow_period": {"type": "int", "default": 200, "min": 3, "max": 500},
    }

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        cleaned = super().validate_params(params)
        if cleaned["fast_period"] >= cleaned["slow_period"]:
            raise ValueError("fast_period must be < slow_period")
        return cleaned

    def evaluate(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        params = self.validate_params(params)
        fast_p = params["fast_period"]
        slow_p = params["slow_period"]
        closes = [c.close for c in candles]
        if len(closes) < slow_p + 1:
            return Signal(Intent.HOLD, reason="Warmup — insufficient candles")

        # Need previous and current SMA pair to detect a single cross.
        prev_fast = _sma(closes[:-1], fast_p)
        prev_slow = _sma(closes[:-1], slow_p)
        curr_fast = _sma(closes, fast_p)
        curr_slow = _sma(closes, slow_p)
        if None in (prev_fast, prev_slow, curr_fast, curr_slow):
            return Signal(Intent.HOLD, reason="Warmup — insufficient candles")

        # Confidence is 1 at a crossover, NOT gap-derived (regression: gap is ~0 at cross).
        if prev_fast <= prev_slow and curr_fast > curr_slow:
            return Signal(
                Intent.ENTER_LONG,
                confidence=Decimal("1"),
                reason=f"Fast SMA({fast_p}) crossed above slow SMA({slow_p})",
            )
        if prev_fast >= prev_slow and curr_fast < curr_slow:
            return Signal(
                Intent.EXIT_LONG,
                confidence=Decimal("1"),
                reason=f"Fast SMA({fast_p}) crossed below slow SMA({slow_p})",
            )
        return Signal(Intent.HOLD, reason="No crossover")


class RsiMeanReversionStrategy(Strategy):
    key = "rsi_mean_reversion"
    display_name = "RSI Mean Reversion"
    param_schema = {
        "period": {"type": "int", "default": 14, "min": 2, "max": 100},
        "oversold": {"type": "int", "default": 30, "min": 1, "max": 50},
        "overbought": {"type": "int", "default": 70, "min": 50, "max": 99},
    }

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        cleaned = super().validate_params(params)
        if cleaned["oversold"] >= cleaned["overbought"]:
            raise ValueError("oversold must be < overbought")
        return cleaned

    def evaluate(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        params = self.validate_params(params)
        period = params["period"]
        closes = [c.close for c in candles]
        if len(closes) < period + 1:
            return Signal(Intent.HOLD, reason="Warmup — insufficient candles")

        rsi = self._rsi(closes, period)
        if rsi is None:
            return Signal(Intent.HOLD, reason="Warmup — insufficient candles")

        # Boundaries: oversold inclusive for entry, overbought inclusive for exit.
        if rsi <= Decimal(params["oversold"]):
            return Signal(
                Intent.ENTER_LONG,
                confidence=Decimal("1"),
                reason=f"RSI({period})={rsi:.2f} <= oversold {params['oversold']}",
            )
        if rsi >= Decimal(params["overbought"]):
            return Signal(
                Intent.EXIT_LONG,
                confidence=Decimal("1"),
                reason=f"RSI({period})={rsi:.2f} >= overbought {params['overbought']}",
            )
        return Signal(Intent.HOLD, reason=f"RSI({period})={rsi:.2f} in neutral band")

    @staticmethod
    def _rsi(closes: list[Decimal], period: int) -> Decimal | None:
        if len(closes) < period + 1:
            return None
        gains = Decimal("0")
        losses = Decimal("0")
        for i in range(-period, 0):
            delta = closes[i] - closes[i - 1]
            if delta >= 0:
                gains += delta
            else:
                losses -= delta
        avg_gain = gains / Decimal(period)
        avg_loss = losses / Decimal(period)
        if avg_loss == 0:
            return Decimal("100")
        rs = avg_gain / avg_loss
        return Decimal("100") - (Decimal("100") / (Decimal("1") + rs))


STRATEGY_REGISTRY: dict[str, Strategy] = {
    SmaCrossoverStrategy.key: SmaCrossoverStrategy(),
    RsiMeanReversionStrategy.key: RsiMeanReversionStrategy(),
}


def get_strategy(key: str) -> Strategy:
    try:
        return STRATEGY_REGISTRY[key]
    except KeyError as exc:
        raise ValueError(f"Unknown strategy: {key}") from exc


def list_strategies() -> list[dict[str, Any]]:
    return [
        {
            "key": s.key,
            "display_name": s.display_name,
            "param_schema": s.param_schema,
        }
        for s in STRATEGY_REGISTRY.values()
    ]
