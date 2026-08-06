# Live trading risk disclosure

**Display this (or counsel-approved equivalent) at live-mode activation — not only in Terms.**

By enabling live trading you acknowledge:

1. **You can lose money.** Strategies may lose part or all of capital allocated on your venue account.
2. **No guarantees.** TRADΞOS does not guarantee profits, returns, or that any strategy will perform as in shadow or backtest.
3. **Shadow ≠ live.** Shadow and simulated results use synthetic fills; live execution faces latency, partial fills, rejections, and venue rules.
4. **Your keys, your venue.** Orders are placed on **your** broker account using keys you provide. We do not custody funds.
5. **Software risk.** Bugs, outages, or misconfiguration may cause missed trades, delayed exits, or unexpected behaviour. Risk controls reduce but do not eliminate this.
6. **You control parameters.** You select strategy, size, and risk limits. The platform executes your configuration.
7. **Regulatory.** This software is not a substitute for licensed financial advice or discretionary portfolio management.

Required UI checkbox text (example):

> I understand live trading can lose money and that TRADΞOS does not guarantee returns.

Server gate: `acknowledge_live_risk: true` plus TOTP and platform legal flags.
