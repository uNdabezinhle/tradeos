"""Backtest optimizer: search parameters, then test whether the winner is real.

1. **Search.** Ranges come from each strategy's parameter schema (or the
   user's own), optionally with stop-loss / take-profit as extra dimensions.
   Small spaces are searched exhaustively, large ones by seeded random sample.
2. **Rank** by an objective (return, Sharpe or Calmar) among candidates that
   meet the constraints (minimum trades, maximum drawdown).
3. **Check for overfitting**, because the best of many backtests is usually
   lucky:
   * PBO (probability of backtest overfitting, Bailey et al. CSCV): split the
     history into 8 blocks; for every way of choosing 4 of them as "in
     sample", see where the in-sample winner ranks on the other 4. PBO is the
     share of splits where it lands in the bottom half.
   * Walk-forward on the top candidates: pick the best on each in-sample
     window, run it blind on the next window. Efficiency = out-of-sample
     return per bar ÷ in-sample return per bar.
   * Plateau: neighbours of the winner (one step away on one parameter) should
     do nearly as well; a lone spike is fragile.
4. **Verdict:** robust / fragile / likely_overfit / no_viable.

Everything is SIMULATED; a good verdict lowers the odds of an overfit, it
doesn't promise profit.
"""

from __future__ import annotations

import itertools
import math
import random
import statistics
from decimal import Decimal
from typing import Any

from bots.backtest import DISCLAIMER, run_backtest
from bots.strategies import get_strategy
from bots.walkforward import fold_bounds

MAX_TRIALS = 200
DEFAULT_TRIALS = 60
BLOCKS = 8
TOP_K_WALK_FORWARD = 8
OBJECTIVES = ("total_return", "sharpe", "calmar")
RISK_SPACE = {
    "stop_loss_pct": [Decimal("2"), Decimal("3"), Decimal("5"), Decimal("8")],
    "take_profit_pct": [None, Decimal("5"), Decimal("10"), Decimal("20")],
}


class OptimizeError(ValueError):
    pass


# ------------------------------------------------------------------ search space
def _auto_values(spec: dict[str, Any], steps: int = 5) -> list[Any]:
    default = spec.get("default")
    if default is None or spec.get("type") not in ("int", "float"):
        return [default]
    lo = max(spec.get("min", default * 0.5), default * 0.5)
    hi = min(spec.get("max", default * 2), default * 2)
    if hi <= lo:
        return [default]
    raw = [lo + (hi - lo) * i / (steps - 1) for i in range(steps)] + [default]
    if spec["type"] == "int":
        vals = sorted({int(round(v)) for v in raw})
    else:
        vals = sorted({round(float(v), 4) for v in raw})
    return vals


def _user_values(spec: dict[str, Any], raw: Any, name: str) -> list[Any]:
    integer = spec.get("type") == "int"
    if isinstance(raw, list):
        vals = raw
    elif isinstance(raw, dict):
        try:
            lo, hi = float(raw["min"]), float(raw["max"])
            steps = int(raw.get("steps", 5))
        except (KeyError, TypeError, ValueError) as exc:
            raise OptimizeError(f"{name}: give a list or {{min, max, steps}}.") from exc
        if not 2 <= steps <= 20 or hi < lo:
            raise OptimizeError(f"{name}: steps 2–20 and max ≥ min.")
        vals = [lo + (hi - lo) * i / (steps - 1) for i in range(steps)]
    else:
        raise OptimizeError(f"{name}: give a list or {{min, max, steps}}.")
    if not vals or len(vals) > 20:
        raise OptimizeError(f"{name}: 1–20 values.")
    out = []
    for v in vals:
        try:
            out.append(int(round(float(v))) if integer else round(float(v), 6))
        except (TypeError, ValueError) as exc:
            raise OptimizeError(f"{name}: values must be numbers.") from exc
    return sorted(set(out))


def build_space(strategy_key: str, base_params: dict[str, Any], search: dict[str, Any] | None,
                include_risk: bool) -> dict[str, list[Any]]:
    strategy = get_strategy(strategy_key)
    schema = strategy.param_schema or {}
    space: dict[str, list[Any]] = {}
    if search:
        for name, raw in search.items():
            if name not in schema:
                raise OptimizeError(f"Unknown parameter {name!r} for {strategy_key}.")
            space[name] = _user_values(schema[name], raw, name)
    else:
        for name, spec in schema.items():
            vals = _auto_values({**spec, "default": base_params.get(name, spec.get("default"))})
            if len(vals) > 1:
                space[name] = vals
    if include_risk:
        space.update({f"risk:{k}": v for k, v in RISK_SPACE.items()})
    if not space:
        raise OptimizeError("Nothing to optimise: this strategy has no numeric parameters. "
                            "Turn on stop-loss / take-profit search instead.")
    return space


def candidates(space: dict[str, list[Any]], trials: int, seed: int = 42) -> list[dict[str, Any]]:
    keys = list(space)
    total = math.prod(len(v) for v in space.values())
    if total <= trials:
        return [dict(zip(keys, combo, strict=True)) for combo in itertools.product(*space.values())]
    rng = random.Random(seed)
    seen: set[tuple] = set()
    out = []
    while len(out) < trials:
        combo = tuple(rng.choice(space[k]) for k in keys)
        if combo not in seen:
            seen.add(combo)
            out.append(dict(zip(keys, combo, strict=True)))
    return out


# ------------------------------------------------------------------ scoring
def _score(metrics: dict[str, Any], objective: str) -> float:
    ret = float(metrics.get("total_return_pct", 0))
    if objective == "sharpe":
        return float(metrics.get("sharpe", 0))
    if objective == "calmar":
        dd = float(metrics.get("max_drawdown_pct", 0))
        return ret / max(dd, 0.5)
    return ret


def _block_returns(curve: list[dict[str, Any]], blocks: int = BLOCKS) -> list[float]:
    eq = [float(p["equity"]) for p in curve]
    if len(eq) < blocks * 2:
        return []
    size = len(eq) // blocks
    out = []
    for b in range(blocks):
        start = eq[b * size - 1] if b > 0 else eq[0]
        end = eq[(b + 1) * size - 1] if b < blocks - 1 else eq[-1]
        out.append(end / start - 1 if start > 0 else 0.0)
    return out


def pbo(matrix: list[list[float]]) -> float | None:
    """CSCV probability of backtest overfitting.

    ``matrix[c][b]`` is candidate c's return in block b. Returns the share of
    in-sample/out-of-sample splits where the in-sample winner ranks in the
    bottom half out of sample.
    """
    rows = [r for r in matrix if r]
    if len(rows) < 2:
        return None
    blocks = len(rows[0])
    half = blocks // 2
    below = splits = 0
    for is_idx in itertools.combinations(range(blocks), half):
        oos_idx = [b for b in range(blocks) if b not in is_idx]
        is_perf = [sum(r[b] for b in is_idx) for r in rows]
        oos_perf = [sum(r[b] for b in oos_idx) for r in rows]
        best = max(range(len(rows)), key=lambda i: is_perf[i])
        # Relative OOS rank of the IS winner in (0, 1).
        rank = sum(1 for v in oos_perf if v < oos_perf[best]) + \
            0.5 * (sum(1 for v in oos_perf if v == oos_perf[best]) - 1)
        omega = (rank + 1) / (len(rows) + 1)
        splits += 1
        if omega <= 0.5:
            below += 1
    return below / splits if splits else None


# ------------------------------------------------------------------ runner
def _split(cand: dict[str, Any], base_params: dict[str, Any], base_risk: dict[str, Any]):
    params = {**base_params, **{k: v for k, v in cand.items() if not k.startswith("risk:")}}
    risk = {**base_risk, **{k[5:]: v for k, v in cand.items() if k.startswith("risk:")}}
    return params, risk


def _run(strategy_key, params, risk, candles, symbol, allocation, trade_start, extra):
    return run_backtest(
        strategy_key=strategy_key, strategy_params=params, symbol=symbol, candles=candles,
        allocation=allocation, max_position_pct=risk["max_position_pct"],
        stop_loss_pct=risk["stop_loss_pct"], take_profit_pct=risk["take_profit_pct"],
        trade_start=trade_start, **extra,
    )


def _jsonable(d: dict[str, Any]) -> dict[str, Any]:
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in d.items()}


def optimize(
    *,
    strategy_key: str,
    base_params: dict[str, Any],
    candles,
    symbol: str,
    allocation: Decimal = Decimal("10000"),
    search: dict[str, Any] | None = None,
    include_risk: bool = False,
    objective: str = "total_return",
    trials: int = DEFAULT_TRIALS,
    min_trades: int = 10,
    max_drawdown_pct: Decimal | None = None,
    max_position_pct: Decimal = Decimal("25"),
    stop_loss_pct: Decimal | None = Decimal("5"),
    take_profit_pct: Decimal | None = None,
    folds: int = 4,
    seed: int = 42,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if objective not in OBJECTIVES:
        raise OptimizeError(f"objective must be one of {', '.join(OBJECTIVES)}")
    if not 5 <= trials <= MAX_TRIALS:
        raise OptimizeError(f"trials must be between 5 and {MAX_TRIALS}")
    if len(candles) < 200:
        raise OptimizeError("Need at least 200 bars to optimise.")
    extra = extra or {}
    strategy = get_strategy(strategy_key)
    base_params = strategy.validate_params(base_params or {})
    base_risk = {"max_position_pct": max_position_pct, "stop_loss_pct": stop_loss_pct,
                 "take_profit_pct": take_profit_pct}
    space = build_space(strategy_key, base_params, search, include_risk)
    cands = candidates(space, trials, seed)
    base_key = {k: (base_params.get(k) if not k.startswith("risk:") else base_risk[k[5:]])
                for k in space}
    if base_key not in cands:
        cands.append(base_key)
    warmup = max(50, len(candles) // 10)

    rows = []
    for cand in cands:
        params, risk = _split(cand, base_params, base_risk)
        try:
            params = strategy.validate_params(params)
            res = _run(strategy_key, params, risk, candles, symbol, allocation, warmup, extra)
        except ValueError:
            continue  # e.g. fast period ≥ slow period
        m = res.metrics
        ok = m["trades"] >= min_trades and (
            max_drawdown_pct is None or Decimal(m["max_drawdown_pct"]) <= max_drawdown_pct)
        rows.append({"candidate": cand, "params": params, "risk": risk, "metrics": m,
                     "score": _score(m, objective), "passes": ok,
                     "blocks": _block_returns(res.equity_curve),
                     "is_base": cand == base_key})
    if not rows:
        raise OptimizeError("No parameter combination could be backtested.")

    viable = sorted((r for r in rows if r["passes"]), key=lambda r: r["score"], reverse=True)
    base_row = next((r for r in rows if r["is_base"]), None)
    result: dict[str, Any] = {
        "mode": "SIMULATED", "disclaimer": DISCLAIMER, "objective": objective,
        "search_space": {k: [str(v) if isinstance(v, Decimal) else v for v in vals]
                         for k, vals in space.items()},
        "method": "grid" if math.prod(len(v) for v in space.values()) <= trials else "random",
        "tested": len(rows), "viable": len(viable),
        "baseline": _row_out(base_row) if base_row else None,
    }
    if not viable:
        result.update({
            "verdict": "no_viable",
            "verdict_reasons": [f"No combination made at least {min_trades} trades"
                                + (f" within {max_drawdown_pct}% drawdown"
                                   if max_drawdown_pct is not None else "") + "."],
            "best": None, "top": [_row_out(r) for r in sorted(
                rows, key=lambda r: r["score"], reverse=True)[:10]],
        })
        return result

    best = viable[0]
    diag: dict[str, Any] = {}
    diag["pbo"] = pbo([r["blocks"] for r in viable])
    diag["plateau"] = _plateau(best, viable, space)
    diag["walk_forward"] = _walk_forward(strategy_key, strategy, viable[:TOP_K_WALK_FORWARD],
                                         candles, symbol, allocation, objective, folds, extra)
    verdict, reasons = _verdict(diag, best)
    result.update({
        "verdict": verdict, "verdict_reasons": reasons, "diagnostics": diag,
        "best": _row_out(best),
        "improvement_vs_baseline": (
            round(best["score"] - base_row["score"], 4) if base_row else None),
        "top": [_row_out(r) for r in viable[:20]],
    })
    return result


def _row_out(r: dict[str, Any]) -> dict[str, Any]:
    keep = ("total_return_pct", "sharpe", "max_drawdown_pct", "win_rate_pct", "trades",
            "fees_paid", "short_entries")
    return {"params": r["params"], "risk": _jsonable(r["risk"]), "score": round(r["score"], 4),
            "passes": r["passes"], "is_baseline": r["is_base"],
            "metrics": {k: r["metrics"].get(k) for k in keep}}


def _plateau(best, viable, space) -> dict[str, Any] | None:
    """Mean score of one-step neighbours ÷ best score."""
    if best["score"] <= 0:
        return None
    index = {k: {v: i for i, v in enumerate(vals)} for k, vals in space.items()}
    by_key = {tuple(sorted((k, str(v)) for k, v in r["candidate"].items())): r for r in viable}
    neighbours = []
    for k, vals in space.items():
        i = index[k].get(best["candidate"][k])
        if i is None:
            continue
        for j in (i - 1, i + 1):
            if 0 <= j < len(vals):
                cand = {**best["candidate"], k: vals[j]}
                hit = by_key.get(tuple(sorted((a, str(b)) for a, b in cand.items())))
                if hit:
                    neighbours.append(hit["score"])
    if not neighbours:
        return None
    ratio = statistics.mean(neighbours) / best["score"]
    return {"neighbours": len(neighbours), "ratio": round(ratio, 3)}


def _walk_forward(strategy_key, strategy, top, candles, symbol, allocation, objective, folds,
                  extra) -> dict[str, Any] | None:
    try:
        bounds = fold_bounds(len(candles), folds, Decimal("70"), False)
    except ValueError:
        return None
    rows, picks = [], []
    for train_start, train_end, test_end in bounds:
        is_scores = []
        for r in top:
            try:
                res = _run(strategy_key, r["params"], r["risk"], candles[:train_end], symbol,
                           allocation, train_start, extra)
            except ValueError:
                continue
            is_scores.append((_score(res.metrics, objective), r,
                              float(res.metrics["total_return_pct"])))
        if not is_scores:
            continue
        _, chosen, is_ret = max(is_scores, key=lambda t: t[0])
        oos = _run(strategy_key, chosen["params"], chosen["risk"], candles[:test_end], symbol,
                   allocation, train_end, extra)
        oos_ret = float(oos.metrics["total_return_pct"])
        picks.append(id(chosen))
        rows.append({
            "in_sample_bars": train_end - train_start, "out_of_sample_bars": test_end - train_end,
            "chosen_params": chosen["params"], "in_sample_return_pct": round(is_ret, 2),
            "out_of_sample_return_pct": round(oos_ret, 2),
            "is_per_bar": is_ret / max(train_end - train_start, 1),
            "oos_per_bar": oos_ret / max(test_end - train_end, 1),
        })
    if not rows:
        return None
    is_pb = statistics.mean(r.pop("is_per_bar") for r in rows)
    oos_pb = statistics.mean(r.pop("oos_per_bar") for r in rows)
    modal = max(set(picks), key=picks.count)
    return {
        "folds": rows,
        "oos_return_pct_total": round(sum(r["out_of_sample_return_pct"] for r in rows), 2),
        "efficiency": round(oos_pb / is_pb, 3) if is_pb > 0 else None,
        "param_stability": round(picks.count(modal) / len(picks), 2),
        "profitable_folds": sum(1 for r in rows if r["out_of_sample_return_pct"] > 0),
    }


def _verdict(diag: dict[str, Any], best: dict[str, Any]) -> tuple[str, list[str]]:
    reasons, level = [], "robust"
    p = diag.get("pbo")
    if p is not None:
        if p > 0.5:
            level = "likely_overfit"
            reasons.append(f"PBO {p:.0%}: the in-sample winner usually lands in the bottom half "
                           "out of sample.")
        else:
            reasons.append(f"PBO {p:.0%} (below 50% is good).")
    wf = diag.get("walk_forward")
    if wf:
        eff = wf.get("efficiency")
        if wf["oos_return_pct_total"] <= 0:
            level = level if level == "likely_overfit" else "fragile"
            reasons.append(f"Walk-forward lost {wf['oos_return_pct_total']}% out of sample.")
        elif eff is not None and eff < 0.3:
            level = level if level == "likely_overfit" else "fragile"
            reasons.append(f"Walk-forward efficiency {eff}: out-of-sample kept under 30% of "
                           "the in-sample edge.")
        else:
            reasons.append(f"Walk-forward made {wf['oos_return_pct_total']}% out of sample in "
                           f"{wf['profitable_folds']}/{len(wf['folds'])} profitable folds.")
    plat = diag.get("plateau")
    if plat and plat["ratio"] < 0.5:
        level = level if level == "likely_overfit" else "fragile"
        reasons.append(f"Neighbouring settings score only {plat['ratio']:.0%} of the best: "
                       "it's a spike, not a plateau.")
    elif plat:
        reasons.append(f"Neighbouring settings keep {plat['ratio']:.0%} of the best score.")
    if best["score"] <= 0:
        level = level if level == "likely_overfit" else "fragile"
        reasons.append("Even the best combination didn't make money.")
    return level, reasons
