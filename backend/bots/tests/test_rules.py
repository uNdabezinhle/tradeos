"""No-code strategy builder: validation, indicators, evaluation, API."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from bots import rules as R
from bots.backtest import generate_synthetic_candles, run_backtest
from bots.models import Bot, CustomStrategy
from bots.risk import Intent
from bots.strategies import Candle, get_strategy, list_strategies

User = get_user_model()
D = Decimal


def candles(closes, highs=None, lows=None):
    highs = highs or closes
    lows = lows or closes
    return [Candle(D(str(c)), D(str(h)), D(str(lo)), D(str(c)), D("1"), i * 3600)
            for i, (c, h, lo) in enumerate(zip(closes, highs, lows, strict=True))]


CROSS = {"long_entry": {"all": [{"left": {"ind": "sma", "period": 2}, "op": "crosses_above",
                                  "right": {"ind": "sma", "period": 4}}]},
         "long_exit": {"any": [{"left": {"ind": "sma", "period": 2}, "op": "crosses_below",
                                "right": {"ind": "sma", "period": 4}}]}}


# ------------------------------------------------------------------ validation
def test_validate_fills_defaults_and_explains():
    clean = R.validate_rules({"long_entry": {"all": [
        {"left": {"ind": "rsi"}, "op": "<", "right": {"value": "30"}},
        {"left": {"ind": "close"}, "op": "crosses_above",
         "right": {"ind": "highest", "period": 20, "offset": 1}},
    ]}})
    cond = clean["long_entry"]["all"][0]
    assert cond["left"] == {"ind": "rsi", "period": 14, "offset": 0}
    assert cond["right"] == {"value": 30.0}
    assert R.explain(clean)["long_entry"] == \
        "(RSI(14) < 30 AND close crosses above highest(20) [1 bar ago])"


@pytest.mark.parametrize("bad,msg", [
    ({}, "at least one entry"),
    ({"long_exit": {"all": [{"left": {"ind": "close"}, "op": ">", "right": {"value": 1}}]}},
     "at least one entry"),
    ({"long_entry": {"all": []}}, "at least one condition"),
    ({"long_entry": {"all": [{"left": {"ind": "foo"}, "op": ">", "right": {"value": 1}}]}},
     "unknown indicator"),
    ({"long_entry": {"all": [{"left": {"ind": "sma", "period": 500}, "op": ">",
                              "right": {"value": 1}}]}}, "between"),
    ({"long_entry": {"all": [{"left": {"value": 3}, "op": ">", "right": {"value": 1}}]}},
     "left side"),
    ({"long_entry": {"all": [{"left": {"ind": "close"}, "op": "~", "right": {"value": 1}}]}},
     "unknown comparison"),
    ({"long_entry": {"all": [{"left": {"ind": "macd", "fast": 30, "slow": 20}, "op": ">",
                              "right": {"value": 0}}]}}, "fast period"),
    ({"long_entry": {"all": [{"all": [{"all": [{"all": [
        {"left": {"ind": "close"}, "op": ">", "right": {"value": 1}}]}]}]}]}}, "nest"),
    ({"middle": {}}, "Unknown section"),
])
def test_validation_errors(bad, msg):
    with pytest.raises(R.RuleError, match=msg):
        R.validate_rules(bad)


def test_condition_cap():
    cond = {"left": {"ind": "close"}, "op": ">", "right": {"value": 1}}
    with pytest.raises(R.RuleError, match="At most"):
        R.validate_rules({"long_entry": {"all": [cond] * 21}})


# ------------------------------------------------------------------ indicators
def test_indicator_values():
    cs = candles([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], highs=[2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
                 lows=[0, 1, 2, 3, 4, 5, 6, 7, 8, 9])
    book = R._Book(cs)
    assert book.at({"ind": "sma", "period": 3}) == pytest.approx(9.0)
    assert book.at({"ind": "sma", "period": 3, "offset": 1}) == pytest.approx(8.0)
    assert book.at({"ind": "rsi", "period": 5}) == 100.0  # only gains
    assert book.at({"ind": "highest", "period": 3}) == 11
    assert book.at({"ind": "lowest", "period": 3}) == 7
    assert book.at({"ind": "roc", "period": 5}) == pytest.approx(100.0)
    assert book.at({"ind": "stoch_k", "period": 3}) == pytest.approx(75.0)
    assert book.at({"ind": "sma", "period": 50}) is None  # not enough history
    bb_up = book.at({"ind": "bb_upper", "period": 4, "std": 2.0})
    bb_lo = book.at({"ind": "bb_lower", "period": 4, "std": 2.0})
    assert bb_up > 8.5 > bb_lo and bb_up - 8.5 == pytest.approx(8.5 - bb_lo)
    assert book.at({"ind": "macd_hist", "fast": 2, "slow": 3, "signal": 2}) is not None


# ------------------------------------------------------------------ evaluation
def test_cross_entry_and_exit():
    up = candles([10, 10, 10, 10, 9, 8, 12])
    assert R.evaluate_rules(R.validate_rules(CROSS), up, "long").intent == Intent.ENTER_LONG
    down = candles([10, 10, 10, 10, 11, 12, 8])
    sig = R.evaluate_rules(R.validate_rules(CROSS), down, "long")
    assert sig.intent == Intent.EXIT_LONG and "crosses below" in sig.reason
    assert R.evaluate_rules(R.validate_rules(CROSS), candles([10] * 8), "long").intent == \
        Intent.HOLD


def test_rising_and_any_group_and_warmup():
    rules = R.validate_rules({"long_entry": {"any": [
        {"left": {"ind": "close"}, "op": "rising", "bars": 3},
        {"left": {"ind": "sma", "period": 100}, "op": ">", "right": {"value": 0}},
    ]}})
    assert R.evaluate_rules(rules, candles([1, 2, 3, 4]), "long").intent == Intent.ENTER_LONG
    assert R.evaluate_rules(rules, candles([1, 3, 2, 4]), "long").intent == Intent.HOLD


def test_strategy_registration_and_short_side():
    s = get_strategy("custom_rules")
    assert "custom_rules" not in [x["key"] for x in list_strategies()]
    rules = {"short_entry": {"all": [{"left": {"ind": "close"}, "op": "falling", "bars": 2}]}}
    params = s.validate_params({"rules": rules})
    assert s.evaluate(candles([3, 2, 1]), params).intent == Intent.HOLD
    assert s.evaluate_short(candles([3, 2, 1]), params).intent == Intent.ENTER_SHORT
    with pytest.raises(ValueError):
        s.validate_params({})


def test_backtest_runs_with_custom_rules():
    tmpl = next(t for t in __import__("bots.views", fromlist=["x"]).RULE_TEMPLATES
                if t["name"].startswith("20-bar"))
    res = run_backtest(strategy_key="custom_rules", strategy_params={"rules": tmpl["rules"]},
                       symbol="BTC/USDT", candles=generate_synthetic_candles(400),
                       allocation=D("10000"), allow_short=True)
    assert res.metrics["trades"] >= 2 and res.metrics["short_entries"] >= 1


# ------------------------------------------------------------------ API
@pytest.fixture
def alice(db):
    return User.objects.create_user(email="alice@example.co.za", password="SecurePass1234!")


def api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def test_catalogue_validate_and_crud(alice):
    c = api(alice)
    cat = c.get("/api/v1/rules/").data
    assert any(i["key"] == "macd_signal" for i in cat["indicators"]) and cat["templates"]
    for t in cat["templates"]:
        assert c.post("/api/v1/rules/validate/", {"rules": t["rules"]},
                      format="json").data["valid"]
    r = c.post("/api/v1/rules/validate/", {"rules": {}}, format="json")
    assert r.status_code == 400 and "entry" in r.data["detail"]
    r = c.post("/api/v1/custom-strategies/", {"name": "Cross", "rules": CROSS}, format="json")
    assert r.status_code == 201 and "crosses above" in r.data["explain"]["long_entry"]
    sid = r.data["id"]
    assert c.patch(f"/api/v1/custom-strategies/{sid}/", {"rules": {"x": 1}},
                   format="json").status_code == 400
    other = User.objects.create_user(email="o@example.co.za", password="SecurePass1234!")
    assert api(other).get(f"/api/v1/custom-strategies/{sid}/").status_code == 404


def test_bot_from_saved_strategy_copies_rules(alice):
    saved = CustomStrategy.objects.create(owner=alice, name="Cross",
                                          rules=R.validate_rules(CROSS))
    r = api(alice).post("/api/v1/bots/", {"name": "Rules bot", "venue": "paper",
                                          "symbol": "BTC/USDT", "interval": "1h",
                                          "custom_strategy_id": str(saved.id)}, format="json")
    assert r.status_code == 201, r.data
    bot = Bot.objects.get(id=r.data["id"])
    assert bot.strategy_key == "custom_rules"
    assert bot.strategy_params["rules"]["long_entry"]["all"][0]["op"] == "crosses_above"
    saved.rules = R.validate_rules({"long_entry": {"all": [
        {"left": {"ind": "close"}, "op": ">", "right": {"value": 1}}]}})
    saved.save()
    bot.refresh_from_db()
    assert "long_exit" in bot.strategy_params["rules"]  # bots keep their own copy
    other = User.objects.create_user(email="o@example.co.za", password="SecurePass1234!")
    r = api(other).post("/api/v1/bots/", {"name": "x", "venue": "paper", "symbol": "BTC/USDT",
                                          "interval": "1h", "custom_strategy_id": str(saved.id)},
                        format="json")
    assert r.status_code == 400


def test_reason_redaction_for_private_listings():
    from marketplace.services import redact_reason
    reason = ("Entry rule: (RSI(14) < 30 AND EMA(50) crosses above EMA(200) "
              "AND close > highest(20) [1 bar ago] AND MACD(12, 26) >= -0.5)")
    out = redact_reason(reason)
    assert out == ("Entry rule: (RSI < N AND EMA crosses above EMA AND close > N "
                   "AND MACD >= N)") or not any(ch.isdigit() for ch in out), out
