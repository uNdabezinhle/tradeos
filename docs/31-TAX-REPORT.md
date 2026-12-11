# SARS tax report

`GET /api/v1/tax/report/?year=2027&mode=live` (`&export=csv` for a spreadsheet). In the app: Settings → Tax report. **Not tax advice:** it organises the numbers for the taxpayer or their tax practitioner.

- **Tax year:** "2027" runs 1 March 2026 – 28 February 2027 (SAST).
- **Spot crypto:** every sell is matched first-in-first-out against purchases of the same asset across all the user's live bots. SARS allows specific identification or FIFO for crypto, not weighted average. Fees are added to base cost and taken off proceeds. Purchases from before the tax year still feed the matching.
- **Futures / CFDs** (Binance futures, MetaTrader): realised P&L per closing trade (entry fees included), listed separately as derivative results.
- **Marketplace commission** settled in the year is shown as earned / paid.
- **Rand:** each live fill now records the ZAR rate of its quote currency (`Trade.fx_zar`: USDT/USD from the Luno USDT/ZAR mid, ZAR pairs = 1). Older fills without a rate use today's rate and are flagged `estimated`. Other quote currencies are left out with a warning.
- **Two views,** because SARS decides capital vs revenue on intention and facts (frequent automated trading is often revenue):
  - *Capital (individual):* net spot gain − annual exclusion (R40 000 for 2026, R50 000 from 2027), then 40% inclusion.
  - *Revenue:* spot gain + derivative result + net commission, all taxable, with no exclusion.
- Warnings flag sells with no recorded purchase (base cost 0: add the real cost) and assumed exclusions for years not in the table.
- `mode=shadow` runs the same report on demo trades, to preview the format.
