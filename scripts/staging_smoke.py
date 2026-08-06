#!/usr/bin/env python3
"""
Staging / demo readiness smoke.

Checks:
  1. Health endpoint
  2. Demo status (worker/beat signals when available)
  3. Django check_prod_ready (optional --strict)
  4. Full API partner path (register → seed → bot → start → backtest)

Usage:
  python scripts/staging_smoke.py
  python scripts/staging_smoke.py --base http://127.0.0.1:8000
  python scripts/staging_smoke.py --prod-check --strict
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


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
    except urllib.error.URLError as e:
        return 0, {"detail": str(e.reason)}


def step(name: str, ok: bool, detail: str = "") -> bool:
    mark = "OK" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))
    return ok


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base", default=os.environ.get("TRADEOS_API", "http://127.0.0.1:8000"))
    p.add_argument("--prod-check", action="store_true", help="Run manage.py check_prod_ready")
    p.add_argument("--strict", action="store_true")
    p.add_argument("--skip-api-flow", action="store_true")
    args = p.parse_args()
    base = args.base.rstrip("/")
    failed = 0

    print(f"Staging smoke against {base}\n")

    code, health = req(base, "GET", "/api/v1/ops/health/")
    if not step("Health endpoint", code == 200, str(health.get("status", health))):
        failed += 1
        print("API not reachable — start demo stack first (scripts/dev_demo.ps1).")
        return 1

    code, demo = req(base, "GET", "/api/v1/ops/demo-status/")
    if code == 200:
        step(
            "Demo status",
            True,
            f"beat_paused={demo.get('beat_paused')} celery_eager={demo.get('celery_task_always_eager')}",
        )
        if demo.get("beat_paused"):
            print("  tip: python manage.py pause_beat --resume")
        if demo.get("celery_task_always_eager"):
            print("  tip: for real scheduled ticks, run worker+beat (dev_demo.ps1)")
        if demo.get("warnings"):
            for w in demo["warnings"]:
                print(f"  warn: {w}")
    else:
        failed += step("Demo status", False, str(demo)) or 1

    if args.prod_check:
        cmd = [
            sys.executable,
            str(ROOT / "backend" / "manage.py"),
            "check_prod_ready",
        ]
        if args.strict:
            cmd.append("--strict")
        print("\n→ manage.py check_prod_ready")
        r = subprocess.run(
            cmd,
            cwd=str(ROOT / "backend"),
            env={**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings"},
        )
        if r.returncode != 0:
            failed += 1
            step("check_prod_ready", False, f"exit {r.returncode}")
        else:
            step("check_prod_ready", True)

    if not args.skip_api_flow:
        print("\n→ Partner API flow")
        email = f"stage-{uuid4().hex[:8]}@example.co.za"
        password = "SecurePass1234!"
        code, body = req(
            base,
            "POST",
            "/api/v1/auth/register/",
            {"email": email, "password": password, "country": "ZA"},
        )
        if not step("Register", code == 201, email):
            failed += 1
        else:
            code, body = req(
                base,
                "POST",
                "/api/v1/auth/login/",
                {"email": email, "password": password},
            )
            if not step("Login", code == 200 and "access" in body):
                failed += 1
            else:
                token = body["access"]
                code, body = req(
                    base, "POST", "/api/v1/wallet/seed/", {"amount": "10000"}, token
                )
                step("Seed cash", code == 200, str(body.get("balance", body)))
                if code != 200:
                    failed += 1
                code, body = req(
                    base,
                    "POST",
                    "/api/v1/bots/",
                    {
                        "name": "Staging shadow",
                        "venue": "paper",
                        "symbol": "BTC/USDT",
                        "interval": "1h",
                        "strategy_key": "sma_crossover",
                        "strategy_params": {"fast_period": 5, "slow_period": 20},
                        "execution_mode": "shadow",
                    },
                    token,
                )
                if not step("Create bot", code == 201):
                    failed += 1
                else:
                    bot_id = body["id"]
                    code, body = req(
                        base,
                        "POST",
                        "/api/v1/wallet/allocate/",
                        {"bot_id": bot_id, "amount": "2000"},
                        token,
                    )
                    step("Allocate", code == 200)
                    if code != 200:
                        failed += 1
                    code, body = req(
                        base, "POST", f"/api/v1/bots/{bot_id}/start/", {}, token
                    )
                    step("Start bot", code == 200 and body.get("status") == "running")
                    if code != 200:
                        failed += 1
                    code, body = req(
                        base,
                        "POST",
                        "/api/v1/backtest/",
                        {
                            "strategy_key": "sma_crossover",
                            "strategy_params": {"fast_period": 5, "slow_period": 20},
                            "use_synthetic": True,
                            "bars": 50,
                        },
                        token,
                    )
                    step(
                        "Backtest SIMULATED",
                        code == 200 and body.get("mode") == "SIMULATED",
                    )
                    if code != 200:
                        failed += 1
                    # Paystack dry-run tier (DEBUG only)
                    code, body = req(
                        base,
                        "POST",
                        "/api/v1/billing/subscription/checkout/",
                        {
                            "tier": "trader",
                            "provider": "paystack",
                            "dry_run_activate": True,
                        },
                        token,
                    )
                    step(
                        "Billing dry-run (or sandbox)",
                        code in (200, 503),
                        body.get("status", str(code)),
                    )

    print()
    if failed:
        print(f"FAILED with {failed} issue(s)")
        return 1 if args.strict or failed else 1
    print("OK — staging smoke passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
