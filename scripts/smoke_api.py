#!/usr/bin/env python3
"""
End-to-end API smoke against a running server.

  python scripts/smoke_api.py
  python scripts/smoke_api.py --base http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from uuid import uuid4


def req(base: str, method: str, path: str, body=None, token: str | None = None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = urllib.request.Request(
        f"{base}{path}", data=data, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {"detail": raw}
        return e.code, payload


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://127.0.0.1:8000")
    args = p.parse_args()
    base = args.base.rstrip("/")
    email = f"smoke-{uuid4().hex[:8]}@example.co.za"
    password = "SecurePass1234!"

    print(f"→ register {email}")
    code, body = req(
        base,
        "POST",
        "/api/v1/auth/register/",
        {"email": email, "password": password, "country": "ZA"},
    )
    assert code == 201, body

    print("→ login")
    code, body = req(
        base, "POST", "/api/v1/auth/login/", {"email": email, "password": password}
    )
    assert code == 200, body
    token = body["access"]

    print("→ seed cash")
    code, body = req(base, "POST", "/api/v1/wallet/seed/", {"amount": "10000"}, token)
    assert code == 200, body

    print("→ create shadow bot")
    code, body = req(
        base,
        "POST",
        "/api/v1/bots/",
        {
            "name": "Smoke bot",
            "venue": "paper",
            "symbol": "BTC/USDT",
            "interval": "1h",
            "strategy_key": "sma_crossover",
            "strategy_params": {"fast_period": 5, "slow_period": 20},
            "execution_mode": "shadow",
        },
        token,
    )
    assert code == 201, body
    bot_id = body["id"]

    print("→ allocate")
    code, body = req(
        base,
        "POST",
        "/api/v1/wallet/allocate/",
        {"bot_id": bot_id, "amount": "2500"},
        token,
    )
    assert code == 200, body

    print("→ start (immediate tick)")
    code, body = req(base, "POST", f"/api/v1/bots/{bot_id}/start/", {}, token)
    assert code == 200, body
    assert body["status"] == "running", body

    print("→ backtest")
    code, body = req(
        base,
        "POST",
        "/api/v1/backtest/",
        {
            "strategy_key": "sma_crossover",
            "strategy_params": {"fast_period": 5, "slow_period": 20},
            "use_synthetic": True,
            "bars": 80,
        },
        token,
    )
    assert code == 200, body
    assert body.get("mode") == "SIMULATED", body
    assert "disclaimer" in body, body

    print("→ strategies")
    code, body = req(base, "GET", "/api/v1/strategies/", token=token)
    assert code == 200, body

    print("OK — smoke passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as e:
        print(f"FAIL: {e}", file=sys.stderr)
        raise SystemExit(1)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        raise SystemExit(1)
