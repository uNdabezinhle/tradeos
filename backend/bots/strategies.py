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

    # Whether evaluate_short() produces short entries/covers. Strategies that
    # only accumulate (DCA) leave this False and never short.
    supports_short: bool = False

    @abstractmethod
    def evaluate(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        ...

    def evaluate_short(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        """Short-side vote: ENTER_SHORT, EXIT_SHORT or HOLD."""
        return Signal(Intent.HOLD, reason=f"{self.display_name} does not trade short")

    def _mirrored_short(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        """For symmetric strategies: a bearish long-exit is a short entry and a
        bullish long-entry is a short cover."""
        sig = self.evaluate(candles, params)
        if sig.intent == Intent.EXIT_LONG:
            return Signal(Intent.ENTER_SHORT, sig.confidence, sig.reason)
        if sig.intent == Intent.ENTER_LONG:
            return Signal(Intent.EXIT_SHORT, sig.confidence, sig.reason)
        return sig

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
    supports_short = True

    def evaluate_short(self, candles, params):
        return self._mirrored_short(candles, params)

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
    supports_short = True

    def evaluate_short(self, candles, params):
        # Overbought → short, oversold → cover (mirror of the long rule).
        return self._mirrored_short(candles, params)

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


class DonchianBreakoutStrategy(Strategy):
    """Trend following: buy a breakout above the prior N-bar high, exit below the
    prior M-bar low. Channels exclude the current bar so a bar can't break itself."""

    key = "donchian_breakout"
    supports_short = True
    display_name = "Donchian Breakout"
    param_schema = {
        "entry_period": {"type": "int", "default": 20, "min": 2, "max": 400},
        "exit_period": {"type": "int", "default": 10, "min": 2, "max": 400},
    }

    def evaluate(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        params = self.validate_params(params)
        entry_p = params["entry_period"]
        exit_p = params["exit_period"]
        need = max(entry_p, exit_p) + 1
        if len(candles) < need:
            return Signal(Intent.HOLD, reason="Warmup — insufficient candles")

        prior = candles[:-1]
        upper = max(c.high for c in prior[-entry_p:])
        lower = min(c.low for c in prior[-exit_p:])
        close = candles[-1].close
        if close > upper:
            return Signal(
                Intent.ENTER_LONG,
                confidence=Decimal("1"),
                reason=f"Close {close} broke above {entry_p}-bar high {upper}",
            )
        if close < lower:
            return Signal(
                Intent.EXIT_LONG,
                confidence=Decimal("1"),
                reason=f"Close {close} broke below {exit_p}-bar low {lower}",
            )
        return Signal(Intent.HOLD, reason=f"Inside channel [{lower}, {upper}]")

    def evaluate_short(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        """Short a break below the entry-period low; cover above the exit-period high."""
        params = self.validate_params(params)
        entry_p, exit_p = params["entry_period"], params["exit_period"]
        if len(candles) < max(entry_p, exit_p) + 1:
            return Signal(Intent.HOLD, reason="Warmup — insufficient candles")
        prior = candles[:-1]
        low = min(c.low for c in prior[-entry_p:])
        high = max(c.high for c in prior[-exit_p:])
        close = candles[-1].close
        if close < low:
            return Signal(Intent.ENTER_SHORT, Decimal("1"),
                          f"Close {close} broke below {entry_p}-bar low {low}")
        if close > high:
            return Signal(Intent.EXIT_SHORT, Decimal("1"),
                          f"Close {close} broke above {exit_p}-bar high {high}")
        return Signal(Intent.HOLD, reason=f"Inside channel [{low}, {high}]")


class BollingerMeanReversionStrategy(Strategy):
    """Mean reversion: buy a close below the lower band, exit once price is back
    at the middle band (the moving average)."""

    key = "bollinger_mean_reversion"
    supports_short = True
    display_name = "Bollinger Mean Reversion"
    param_schema = {
        "period": {"type": "int", "default": 20, "min": 5, "max": 400},
        "num_std": {"type": "float", "default": 2.0, "min": 0.5, "max": 5.0},
    }

    def evaluate(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        params = self.validate_params(params)
        period = params["period"]
        k = Decimal(str(params["num_std"]))
        closes = [c.close for c in candles]
        if len(closes) < period:
            return Signal(Intent.HOLD, reason="Warmup — insufficient candles")

        window = closes[-period:]
        mid = sum(window, Decimal("0")) / Decimal(period)
        var = sum(((x - mid) ** 2 for x in window), Decimal("0")) / Decimal(period)
        std = var.sqrt() if var > 0 else Decimal("0")
        lower = mid - k * std
        close = closes[-1]
        if std > 0 and close < lower:
            return Signal(
                Intent.ENTER_LONG,
                confidence=Decimal("1"),
                reason=f"Close {close} below lower band {lower:.4f} ({params['num_std']}σ)",
            )
        if close >= mid:
            return Signal(
                Intent.EXIT_LONG,
                confidence=Decimal("1"),
                reason=f"Close {close} back at/above middle band {mid:.4f}",
            )
        return Signal(Intent.HOLD, reason=f"Between lower band {lower:.4f} and mid {mid:.4f}")

    def evaluate_short(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        """Short a close above the upper band; cover back at the middle band."""
        params = self.validate_params(params)
        period = params["period"]
        k = Decimal(str(params["num_std"]))
        closes = [c.close for c in candles]
        if len(closes) < period:
            return Signal(Intent.HOLD, reason="Warmup — insufficient candles")
        window = closes[-period:]
        mid = sum(window, Decimal("0")) / Decimal(period)
        var = sum(((x - mid) ** 2 for x in window), Decimal("0")) / Decimal(period)
        std = var.sqrt() if var > 0 else Decimal("0")
        upper = mid + k * std
        close = closes[-1]
        if std > 0 and close > upper:
            return Signal(Intent.ENTER_SHORT, Decimal("1"),
                          f"Close {close} above upper band {upper:.4f} ({params['num_std']}σ)")
        if close <= mid:
            return Signal(Intent.EXIT_SHORT, Decimal("1"),
                          f"Close {close} back at/below middle band {mid:.4f}")
        return Signal(Intent.HOLD, reason=f"Between mid {mid:.4f} and upper band {upper:.4f}")


class DcaAccumulateStrategy(Strategy):
    """Dollar-cost averaging: buy a slice every N candles, never sell on signal.

    Each buy deploys ``tranche_pct`` % of the *remaining* position cap (risk
    sizing scales by confidence), so slices shrink as the cap fills. Stop-loss,
    take-profit and the drawdown limit still apply. The schedule is derived from
    candle timestamps, so backtest and shadow buy on the same candles."""

    key = "dca_accumulate"
    display_name = "DCA Accumulate"
    param_schema = {
        "every_n_bars": {"type": "int", "default": 24, "min": 1, "max": 1000},
        "tranche_pct": {"type": "float", "default": 10.0, "min": 1.0, "max": 100.0},
    }

    def evaluate(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        params = self.validate_params(params)
        if len(candles) < 2:
            return Signal(Intent.HOLD, reason="Warmup — insufficient candles")
        step = candles[-1].ts - candles[-2].ts
        if step <= 0:
            return Signal(Intent.HOLD, reason="Cannot infer candle interval")
        every = params["every_n_bars"]
        bar_no = candles[-1].ts // step
        if bar_no % every != 0:
            return Signal(Intent.HOLD, reason=f"DCA: next buy in {every - bar_no % every} bar(s)")
        conf = Decimal(str(params["tranche_pct"])) / Decimal("100")
        return Signal(
            Intent.ENTER_LONG,
            confidence=conf,
            reason=f"DCA buy: {params['tranche_pct']}% of remaining cap (every {every} bars)",
        )


def _ema(values: list[Decimal], period: int) -> list[Decimal]:
    """EMA series aligned to ``values`` (seeded with the first SMA)."""
    if len(values) < period:
        return []
    k = Decimal(2) / Decimal(period + 1)
    ema = sum(values[:period], Decimal("0")) / Decimal(period)
    out = [ema]
    for v in values[period:]:
        ema = (v - ema) * k + ema
        out.append(ema)
    return out


class EmaScalpStrategy(Strategy):
    """Scalping: trade fast EMA crosses on short candles, filtered by RSI so it
    joins momentum but skips exhausted moves. Built for 1m/5m bots that exit
    mainly through tight take-profit, stop-loss and a maximum hold time."""

    key = "ema_scalp"
    display_name = "EMA Scalper"
    supports_short = True
    param_schema = {
        "fast_period": {"type": "int", "default": 9, "min": 2, "max": 50},
        "slow_period": {"type": "int", "default": 21, "min": 3, "max": 200},
        "rsi_period": {"type": "int", "default": 7, "min": 2, "max": 50},
        "rsi_long_min": {"type": "float", "default": 50.0, "min": 0, "max": 100},
        "rsi_long_max": {"type": "float", "default": 75.0, "min": 0, "max": 100},
    }

    def _cross(self, candles, params):
        params = self.validate_params(params)
        if params["fast_period"] >= params["slow_period"]:
            raise ValueError("fast_period must be < slow_period")
        closes = [c.close for c in candles]
        need = params["slow_period"] + 2
        if len(closes) < max(need, params["rsi_period"] + 2):
            return None, None, params
        fast = _ema(closes, params["fast_period"])
        slow = _ema(closes, params["slow_period"])
        f_now, f_prev = fast[-1], fast[-2]
        s_now, s_prev = slow[-1], slow[-2]
        rsi = RsiMeanReversionStrategy._rsi(closes, params["rsi_period"])
        if f_prev <= s_prev and f_now > s_now:
            return "up", rsi, params
        if f_prev >= s_prev and f_now < s_now:
            return "down", rsi, params
        return "none", rsi, params

    def evaluate(self, candles, params):
        cross, rsi, p = self._cross(candles, params)
        if cross is None:
            return Signal(Intent.HOLD, reason="Warmup — insufficient candles")
        if cross == "up":
            if Decimal(str(p["rsi_long_min"])) <= rsi <= Decimal(str(p["rsi_long_max"])):
                return Signal(Intent.ENTER_LONG, Decimal("1"),
                              f"EMA{p['fast_period']} crossed above EMA{p['slow_period']}, "
                              f"RSI {rsi:.1f}")
            return Signal(Intent.HOLD, reason=f"Cross up but RSI {rsi:.1f} outside band")
        if cross == "down":
            return Signal(Intent.EXIT_LONG, Decimal("1"),
                          f"EMA{p['fast_period']} crossed below EMA{p['slow_period']}")
        return Signal(Intent.HOLD, reason="No EMA cross")

    def evaluate_short(self, candles, params):
        cross, rsi, p = self._cross(candles, params)
        if cross is None:
            return Signal(Intent.HOLD, reason="Warmup — insufficient candles")
        # Mirror of the long RSI band: short momentum, but not already oversold.
        lo = Decimal("100") - Decimal(str(p["rsi_long_max"]))
        hi = Decimal("100") - Decimal(str(p["rsi_long_min"]))
        if cross == "down":
            if lo <= rsi <= hi:
                return Signal(Intent.ENTER_SHORT, Decimal("1"),
                              f"EMA{p['fast_period']} crossed below EMA{p['slow_period']}, "
                              f"RSI {rsi:.1f}")
            return Signal(Intent.HOLD, reason=f"Cross down but RSI {rsi:.1f} outside band")
        if cross == "up":
            return Signal(Intent.EXIT_SHORT, Decimal("1"),
                          f"EMA{p['fast_period']} crossed above EMA{p['slow_period']}")
        return Signal(Intent.HOLD, reason="No EMA cross")


class GridStrategy(Strategy):
    """Grid trading for ranging markets. Runs on its own engine path
    (bots/grid.py) because it holds one lot per grid line."""

    key = "grid"
    display_name = "Grid (range trading)"
    param_schema = {
        "levels": {"type": "int", "default": 10, "min": 3, "max": 100},
        "range_pct": {"type": "float", "default": 8.0, "min": 1.0, "max": 50.0},
        "lower_price": {"type": "float", "default": 0.0, "min": 0.0},
        "upper_price": {"type": "float", "default": 0.0, "min": 0.0},
        "geometric": {"type": "int", "default": 0, "min": 0, "max": 1},
    }
    supports_short = False
    uses_own_engine = True

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        cleaned = super().validate_params(params)
        lo, hi = cleaned["lower_price"], cleaned["upper_price"]
        if (lo > 0) != (hi > 0):
            raise ValueError("Set both lower_price and upper_price, or neither (use range_pct).")
        if lo > 0 and hi <= lo:
            raise ValueError("upper_price must be above lower_price")
        return cleaned

    def evaluate(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        return Signal(Intent.HOLD, reason="Grid runs on its own engine path")


class TradingViewStrategy(Strategy):
    """Trades only on TradingView alerts sent to the bot's webhook
    (bots/webhooks.py). Ticks still run stop-loss / take-profit / max hold."""

    key = "tradingview"
    display_name = "TradingView alerts"
    param_schema: dict[str, Any] = {}
    supports_short = True

    def evaluate(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        return Signal(Intent.HOLD, reason="Waiting for TradingView alerts")

    def evaluate_short(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        return Signal(Intent.HOLD, reason="Waiting for TradingView alerts")


class CustomRulesStrategy(Strategy):
    """User-built strategy: indicator conditions combined with AND/OR (bots/rules.py)."""

    key = "custom_rules"
    display_name = "Custom rules"
    param_schema: dict[str, Any] = {}
    supports_short = True
    listed = False  # chosen through the strategy builder, not the plain picker

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        from bots.rules import validate_rules

        return {"rules": validate_rules((params or {}).get("rules"))}

    def evaluate(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        from bots.rules import evaluate_rules

        return evaluate_rules(params.get("rules") or {}, candles, "long")

    def evaluate_short(self, candles: list[Candle], params: dict[str, Any]) -> Signal:
        from bots.rules import evaluate_rules

        return evaluate_rules(params.get("rules") or {}, candles, "short")


STRATEGY_REGISTRY: dict[str, Strategy] = {
    SmaCrossoverStrategy.key: SmaCrossoverStrategy(),
    RsiMeanReversionStrategy.key: RsiMeanReversionStrategy(),
    DonchianBreakoutStrategy.key: DonchianBreakoutStrategy(),
    BollingerMeanReversionStrategy.key: BollingerMeanReversionStrategy(),
    DcaAccumulateStrategy.key: DcaAccumulateStrategy(),
    EmaScalpStrategy.key: EmaScalpStrategy(),
    CustomRulesStrategy.key: CustomRulesStrategy(),
    GridStrategy.key: GridStrategy(),
    TradingViewStrategy.key: TradingViewStrategy(),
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
            "supports_short": s.supports_short,
        }
        for s in STRATEGY_REGISTRY.values()
        if getattr(s, "listed", True)
    ]
