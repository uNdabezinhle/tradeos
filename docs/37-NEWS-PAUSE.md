# Pause around big news

Bots can stop opening trades around scheduled, market-moving releases. Open positions keep all their exits (stop-loss, take-profit, trailing, ladder).

- **Bot fields:** `news_pause_minutes` (5–1440: the window before **and** after each event; empty = off) and `news_pause_regions` (`["ZA", "US"]`; empty = all regions). Set in the new-bot wizard's risk step.
- **Events** (`markets.EconomicEvent`): title, region (ZA / US / GLOBAL), impact, time. Only high-impact events pause bots. A blocked entry is logged as a risk rejection starting `News pause:`. The check is part of the shared entry gate, so it applies to strategy signals, grid buys and TradingView alerts alike.
- **Seeded and verified:**
  - US Fed (FOMC) decisions at 2 p.m. New York time: 9 Dec 2026; 27 Jan, 17 Mar, 28 Apr, 9 Jun, 28 Jul, 15 Sep, 17 Nov 2027; 26 Jan 2028. The Fed's revised 2027 schedule (12 Nov 2026) makes the 26–27 Oct meeting a strategy meeting with no decision.
  - SARB MPC announcements (SARB statement of 23 Sep 2026): 28 Jan, 18 Mar, 27 May, 22 Jul, 29 Sep, 25 Nov 2027. 15:00 SAST is used as the time; the default 60-minute window covers the usual release time.
- **Not seeded:** US CPI, US jobs (NFP), SA CPI. Their dates move, so staff add them in Django admin (Markets → Economic events) or with `POST /api/v1/watchlist/events/` (`title`, `region`, `at` with timezone, optional `impact`, `source_url`). Recheck dates against the official calendars each year.
- **Viewing:** `GET /api/v1/watchlist/events/?days=30&regions=ZA,US`. The app shows the next 45 days on the Risk guard screen.
