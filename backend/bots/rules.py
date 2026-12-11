"""No-code strategy rules: indicators compared with AND/OR conditions.

A rule set (stored in strategy_params["rules"]) looks like::

    {
      "long_entry":  {"all": [cond, ...]},          # or {"any": [...]}, nestable
      "long_exit":   {"any": [cond, ...]},
      "short_entry": {...}, "short_exit": {...}      # optional
    }

    cond = {"left": operand, "op": "crosses_above", "right": operand}
    cond = {"left": operand, "op": "rising", "bars": 3}
    operand = {"ind": "rsi", "period": 14, "offset": 0} | {"value": 30}

The strategy is registered as ``custom_rules`` so the engine, backtests,
walk-forward and the marketplace treat it like any built-in strategy.
"""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Any

from bots.risk import Intent, Signal

SECTIONS = ("long_entry", "long_exit", "short_entry", "short_exit")
COMPARE_OPS = {">", "<", ">=", "<="}
CROSS_OPS = {"crosses_above", "crosses_below"}
TREND_OPS = {"rising", "falling"}
OPS = COMPARE_OPS | CROSS_OPS | TREND_OPS
MAX_CONDITIONS = 20
MAX_DEPTH = 3
MAX_PERIOD = 200
MAX_OFFSET = 50

# name -> (label, params with (default, min, max))
INDICATORS: dict[str, dict[str, Any]] = {
    "close": {"label": "Close", "params": {}},
    "open": {"label": "Open", "params": {}},
    "high": {"label": "High", "params": {}},
    "low": {"label": "Low", "params": {}},
    "volume": {"label": "Volume", "params": {}},
    "sma": {"label": "SMA", "params": {"period": (20, 1, MAX_PERIOD)}},
    "ema": {"label": "EMA", "params": {"period": (20, 1, MAX_PERIOD)}},
    "rsi": {"label": "RSI", "params": {"period": (14, 2, MAX_PERIOD)}},
    "bb_upper": {"label": "Bollinger upper", "params": {"period": (20, 2, MAX_PERIOD),
                                                         "std": (2.0, 0.5, 5.0)}},
    "bb_mid": {"label": "Bollinger middle", "params": {"period": (20, 2, MAX_PERIOD)}},
    "bb_lower": {"label": "Bollinger lower", "params": {"period": (20, 2, MAX_PERIOD),
                                                         "std": (2.0, 0.5, 5.0)}},
    "macd": {"label": "MACD", "params": {"fast": (12, 2, 100), "slow": (26, 3, MAX_PERIOD)}},
    "macd_signal": {"label": "MACD signal", "params": {"fast": (12, 2, 100),
                                                         "slow": (26, 3, MAX_PERIOD),
                                                         "signal": (9, 2, 50)}},
    "macd_hist": {"label": "MACD histogram", "params": {"fast": (12, 2, 100),
                                                          "slow": (26, 3, MAX_PERIOD),
                                                          "signal": (9, 2, 50)}},
    "atr": {"label": "ATR", "params": {"period": (14, 2, MAX_PERIOD)}},
    "highest": {"label": "Highest high", "params": {"period": (20, 2, MAX_PERIOD)}},
    "lowest": {"label": "Lowest low", "params": {"period": (20, 2, MAX_PERIOD)}},
    "roc": {"label": "Rate of change %", "params": {"period": (10, 1, MAX_PERIOD)}},
    "stoch_k": {"label": "Stochastic %K", "params": {"period": (14, 2, MAX_PERIOD)}},
}


class RuleError(ValueError):
    pass


# ------------------------------------------------------------------ validation
def _num(raw, name: str, lo: float, hi: float, *, integer: bool) -> float | int:
    try:
        val = int(raw) if integer else float(raw)
    except (TypeError, ValueError) as exc:
        raise RuleError(f"{name} must be a number.") from exc
    if integer and float(raw) != int(raw):
        raise RuleError(f"{name} must be a whole number.")
    if not math.isfinite(val) or val < lo or val > hi:
        raise RuleError(f"{name} must be between {lo} and {hi}.")
    return val


def _clean_operand(op: Any, where: str) -> dict[str, Any]:
    if not isinstance(op, dict):
        raise RuleError(f"{where}: pick an indicator or a number.")
    if "value" in op:
        try:
            v = float(op["value"])
        except (TypeError, ValueError) as exc:
            raise RuleError(f"{where}: value must be a number.") from exc
        if not math.isfinite(v):
            raise RuleError(f"{where}: value must be a number.")
        return {"value": v}
    name = op.get("ind")
    if name not in INDICATORS:
        raise RuleError(f"{where}: unknown indicator {name!r}.")
    out: dict[str, Any] = {"ind": name}
    for p, (default, lo, hi) in INDICATORS[name]["params"].items():
        out[p] = _num(op.get(p, default), f"{where} {p}", lo, hi,
                      integer=isinstance(default, int))
    if name.startswith("macd") and out["fast"] >= out["slow"]:
        raise RuleError(f"{where}: MACD fast period must be below slow.")
    out["offset"] = _num(op.get("offset", 0), f"{where} offset", 0, MAX_OFFSET, integer=True)
    return out


def _clean_node(node: Any, where: str, depth: int, counter: list[int]) -> dict[str, Any]:
    if not isinstance(node, dict):
        raise RuleError(f"{where}: expected a condition or group.")
    if "all" in node or "any" in node:
        if depth >= MAX_DEPTH:
            raise RuleError(f"{where}: groups can nest at most {MAX_DEPTH} deep.")
        key = "all" if "all" in node else "any"
        items = node[key]
        if not isinstance(items, list) or not items:
            raise RuleError(f"{where}: a group needs at least one condition.")
        return {key: [_clean_node(n, where, depth + 1, counter) for n in items]}
    counter[0] += 1
    if counter[0] > MAX_CONDITIONS:
        raise RuleError(f"At most {MAX_CONDITIONS} conditions in a strategy.")
    op = node.get("op")
    if op not in OPS:
        raise RuleError(f"{where}: unknown comparison {op!r}.")
    left = _clean_operand(node.get("left"), f"{where} (left)")
    if "value" in left:
        raise RuleError(f"{where}: the left side must be an indicator.")
    if op in TREND_OPS:
        return {"left": left, "op": op,
                "bars": _num(node.get("bars", 1), f"{where} bars", 1, MAX_OFFSET, integer=True)}
    return {"left": left, "op": op, "right": _clean_operand(node.get("right"),
                                                           f"{where} (right)")}


def validate_rules(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise RuleError("Rules must be an object with long_entry / long_exit / ...")
    unknown = set(raw) - set(SECTIONS)
    if unknown:
        raise RuleError(f"Unknown section(s): {', '.join(sorted(unknown))}.")
    counter = [0]
    out = {}
    for sec in SECTIONS:
        if raw.get(sec):
            out[sec] = _clean_node(raw[sec], sec.replace("_", " "), 0, counter)
    if "long_entry" not in out and "short_entry" not in out:
        raise RuleError("Add at least one entry rule (long or short).")
    return out


def validate_condition(raw: Any) -> dict[str, Any]:
    """One condition or group, for watchlist alerts."""
    return _clean_node(raw, "alert", 0, [0])


def evaluate_condition(node: dict[str, Any], candles) -> tuple[bool | None, dict[str, Any]]:
    """(result, latest operand values) for a validated condition."""
    book = _Book(candles)
    values: dict[str, Any] = {}

    def collect(n):
        if "all" in n or "any" in n:
            for x in n.get("all") or n.get("any"):
                collect(x)
            return
        for side in ("left", "right"):
            op = n.get(side)
            if op and "value" not in op:
                v = book.at(op)
                values[describe_operand(op)] = None if v is None else round(v, 8)

    collect(node)
    return _eval(node, book), values


def lookback(rules: dict[str, Any]) -> int:
    """Bars of history the rules need."""
    need = 2

    def walk(node):
        nonlocal need
        if "all" in node or "any" in node:
            for n in node.get("all") or node.get("any"):
                walk(n)
            return
        for side in ("left", "right"):
            op = node.get(side)
            if not op or "value" in op:
                continue
            span = max([v for k, v in op.items() if k in ("period", "slow")] or [1])
            if op["ind"].startswith("macd"):
                span = op["slow"] * 3 + op.get("signal", 0)
            elif op["ind"] in ("ema", "rsi", "atr"):
                span = op.get("period", 1) * 3
            need = max(need, int(span) + op.get("offset", 0) + node.get("bars", 1) + 2)

    for sec in SECTIONS:
        if sec in rules:
            walk(rules[sec])
    return need


# ------------------------------------------------------------------ explain
def describe_operand(op: dict[str, Any]) -> str:
    if "value" in op:
        v = op["value"]
        return str(int(v)) if float(v).is_integer() else f"{v:g}"
    name = op["ind"]
    label = {"close": "close", "open": "open", "high": "high", "low": "low",
             "volume": "volume"}.get(name)
    if label is None:
        args = [str(op[p]) if not isinstance(op[p], float) else f"{op[p]:g}"
                for p in INDICATORS[name]["params"]]
        short = {"bb_upper": "BB upper", "bb_mid": "BB mid", "bb_lower": "BB lower",
                 "macd_signal": "MACD signal", "macd_hist": "MACD hist", "highest": "highest",
                 "lowest": "lowest", "stoch_k": "Stoch %K", "roc": "ROC"}.get(name, name.upper())
        label = f"{short}({', '.join(args)})"
    if op.get("offset"):
        label += f" [{op['offset']} bar{'s' if op['offset'] > 1 else ''} ago]"
    return label


def describe(node: dict[str, Any]) -> str:
    if "all" in node or "any" in node:
        key = "all" if "all" in node else "any"
        parts = [describe(n) for n in node[key]]
        joined = (" AND " if key == "all" else " OR ").join(parts)
        return f"({joined})" if len(parts) > 1 else joined
    op = node["op"]
    left = describe_operand(node["left"])
    if op in TREND_OPS:
        return f"{left} {op} for {node['bars']} bar{'s' if node['bars'] > 1 else ''}"
    word = {"crosses_above": "crosses above", "crosses_below": "crosses below"}.get(op, op)
    return f"{left} {word} {describe_operand(node['right'])}"


def explain(rules: dict[str, Any]) -> dict[str, str]:
    return {sec: describe(rules[sec]) for sec in SECTIONS if sec in rules}


# ------------------------------------------------------------------ indicators
Series = list[float | None]


def _sma(xs: list[float], n: int) -> Series:
    out: Series = [None] * len(xs)
    s = 0.0
    for i, x in enumerate(xs):
        s += x
        if i >= n:
            s -= xs[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def _ema(xs: list[float], n: int) -> Series:
    out: Series = [None] * len(xs)
    if len(xs) < n:
        return out
    k = 2 / (n + 1)
    prev = sum(xs[:n]) / n
    out[n - 1] = prev
    for i in range(n, len(xs)):
        prev = xs[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def _ema_series(xs: Series, n: int) -> Series:
    start = next((i for i, x in enumerate(xs) if x is not None), None)
    out: Series = [None] * len(xs)
    if start is None:
        return out
    tail = _ema([x for x in xs[start:]], n)  # type: ignore[misc]
    out[start:] = tail
    return out


def _rsi(xs: list[float], n: int) -> Series:
    out: Series = [None] * len(xs)
    if len(xs) <= n:
        return out
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = xs[i] - xs[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / n, losses / n
    out[n] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(n + 1, len(xs)):
        d = xs[i] - xs[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def _std(xs: list[float], n: int) -> Series:
    out: Series = [None] * len(xs)
    for i in range(n - 1, len(xs)):
        w = xs[i - n + 1:i + 1]
        m = sum(w) / n
        out[i] = math.sqrt(sum((x - m) ** 2 for x in w) / n)
    return out


def _atr(h: list[float], lo: list[float], c: list[float], n: int) -> Series:
    trs = [h[0] - lo[0]] + [max(h[i] - lo[i], abs(h[i] - c[i - 1]), abs(lo[i] - c[i - 1]))
                            for i in range(1, len(c))]
    out: Series = [None] * len(c)
    if len(c) < n:
        return out
    prev = sum(trs[:n]) / n
    out[n - 1] = prev
    for i in range(n, len(c)):
        prev = (prev * (n - 1) + trs[i]) / n
        out[i] = prev
    return out


def _window(xs: list[float], n: int, fn) -> Series:
    return [None if i < n - 1 else fn(xs[i - n + 1:i + 1]) for i in range(len(xs))]


class _Book:
    """Computes and caches indicator series for one evaluation."""

    def __init__(self, candles):
        self.o = [float(c.open) for c in candles]
        self.h = [float(c.high) for c in candles]
        self.lo = [float(c.low) for c in candles]
        self.c = [float(c.close) for c in candles]
        self.v = [float(c.volume) for c in candles]
        self.n = len(candles)
        self._cache: dict[tuple, Series] = {}

    def series(self, op: dict[str, Any]) -> Series:
        key = tuple(sorted((k, v) for k, v in op.items() if k != "offset"))
        if key not in self._cache:
            self._cache[key] = self._compute(op)
        return self._cache[key]

    def _compute(self, op: dict[str, Any]) -> Series:
        name, c = op["ind"], self.c
        base = {"close": c, "open": self.o, "high": self.h, "low": self.lo, "volume": self.v}
        if name in base:
            return list(base[name])
        p = op.get("period")
        if name == "sma" or name == "bb_mid":
            return _sma(c, p)
        if name == "ema":
            return _ema(c, p)
        if name == "rsi":
            return _rsi(c, p)
        if name in ("bb_upper", "bb_lower"):
            mid, sd = _sma(c, p), _std(c, p)
            sign = 1 if name == "bb_upper" else -1
            return [None if m is None or s is None else m + sign * op["std"] * s
                    for m, s in zip(mid, sd, strict=True)]
        if name.startswith("macd"):
            fast, slow = _ema(c, op["fast"]), _ema(c, op["slow"])
            macd: Series = [None if f is None or s is None else f - s
                            for f, s in zip(fast, slow, strict=True)]
            if name == "macd":
                return macd
            sig = _ema_series(macd, op["signal"])
            if name == "macd_signal":
                return sig
            return [None if m is None or s is None else m - s
                    for m, s in zip(macd, sig, strict=True)]
        if name == "atr":
            return _atr(self.h, self.lo, c, p)
        if name == "highest":
            return _window(self.h, p, max)
        if name == "lowest":
            return _window(self.lo, p, min)
        if name == "roc":
            return [None if i < p or c[i - p] == 0 else (c[i] / c[i - p] - 1) * 100
                    for i in range(self.n)]
        if name == "stoch_k":
            hh, ll = _window(self.h, p, max), _window(self.lo, p, min)
            return [None if hh[i] is None or hh[i] == ll[i] else
                    (c[i] - ll[i]) / (hh[i] - ll[i]) * 100 for i in range(self.n)]
        raise RuleError(f"Unknown indicator {name}")

    def at(self, op: dict[str, Any], back: int = 0) -> float | None:
        """Operand value `back` bars before the latest closed bar."""
        if "value" in op:
            return op["value"]
        i = self.n - 1 - back - op.get("offset", 0)
        if i < 0:
            return None
        return self.series(op)[i]


def _eval(node: dict[str, Any], book: _Book) -> bool | None:
    """True / False, or None when there isn't enough history yet."""
    if "all" in node:
        results = [_eval(n, book) for n in node["all"]]
        if any(r is False for r in results):
            return False
        return None if any(r is None for r in results) else True
    if "any" in node:
        results = [_eval(n, book) for n in node["any"]]
        if any(r is True for r in results):
            return True
        return None if any(r is None for r in results) else False
    op, left = node["op"], node["left"]
    if op in TREND_OPS:
        vals = [book.at(left, b) for b in range(node["bars"] + 1)]
        if any(v is None for v in vals):
            return None
        pairs = list(zip(vals[:-1], vals[1:], strict=True))  # (newer, older)
        return all(a > b for a, b in pairs) if op == "rising" else all(a < b for a, b in pairs)
    a, b = book.at(left), book.at(node["right"])
    if a is None or b is None:
        return None
    if op in COMPARE_OPS:
        return {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]
    pa, pb = book.at(left, 1), book.at(node["right"], 1)
    if pa is None or pb is None:
        return None
    if op == "crosses_above":
        return pa <= pb and a > b
    return pa >= pb and a < b


def evaluate_rules(rules: dict[str, Any], candles, side: str) -> Signal:
    """side = 'long' or 'short'."""
    entry, exit_ = rules.get(f"{side}_entry"), rules.get(f"{side}_exit")
    if not entry and not exit_:
        return Signal(Intent.HOLD, reason=f"No {side} rules")
    book = _Book(candles)
    want_in = bool(entry) and _eval(entry, book) is True
    want_out = bool(exit_) and _eval(exit_, book) is True
    enter, leave = ((Intent.ENTER_LONG, Intent.EXIT_LONG) if side == "long"
                    else (Intent.ENTER_SHORT, Intent.EXIT_SHORT))
    if want_out and not want_in:
        return Signal(leave, Decimal("1"), f"Exit rule: {describe(exit_)}")
    if want_in and not want_out:
        return Signal(enter, Decimal("1"), f"Entry rule: {describe(entry)}")
    if want_in and want_out:
        return Signal(Intent.HOLD, reason="Entry and exit rules both true; holding")
    return Signal(Intent.HOLD, reason="No rule matched")
