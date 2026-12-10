# MetaTrader 4/5 (via MetaApi)

TRADΞOS connects to MT4 and MT5 through [MetaApi](https://metaapi.cloud), a paid cloud service that hosts the MetaTrader terminal and exposes one REST API for both platforms. Nothing has to run on Windows.

## Connecting an account
1. In MetaApi, add your broker's MT4 or MT5 login. A broker demo account is fine. Note the account ID and region (for example `new-york` or `london`), and create an API token.
2. In TRADΞOS, go to Settings → Venue API keys and choose **MetaTrader 4/5**. Enter:
   - **MetaApi token** (`api_key`)
   - **MetaApi account ID** (`api_secret`)
   - **Region**, plus an optional **symbol suffix** if your broker uses one, such as `.m` (`extra`)

   All of it is Fernet-encrypted at rest, and your broker password stays with MetaApi. Leave "Allow trading" off for a read-only key, which is enough for prices and demo bots.
3. Optional, for staging: set `METAAPI_TOKEN`, `METAAPI_ACCOUNT_ID` and `METAAPI_REGION` on the server to give users without their own connection a shared price feed.

## What works
- **Markets:** USD-quoted only, because P&L is booked in the quote currency and the wallet is USD. The list covers EUR/USD, GBP/USD, AUD/USD, NZD/USD, gold (XAUUSD), silver, WTI (`USOIL`), Brent (`UKOIL`), US30, NAS100, S&P 500 (`US500`), and BTC/ETH CFDs. Broker names vary; the suffix plus the catalogue's `venue_symbol` map the app symbol to the broker's symbol.
- **Demo (shadow):** live broker prices and candles from MetaApi, with paper fills at the bid/ask. Long and short are both allowed, and leverage up to 5x uses the same liquidation guard as futures.
- **Live** (after graduation and the live gates):
  - Market orders through `POST /trade`.
  - Quantity converts to lots using the symbol's `contractSize`, rounded down to `volumeStep`. Orders below `minVolume` are refused with a clear error.
  - Exits close opposite positions (`POSITION_CLOSE_ID`, then `POSITION_PARTIAL`), so netting and hedging accounts both work. Any remainder opens a new position.
  - Fill price is the touch at order time, because MetaApi's trade reply doesn't include a price.
- **Backtests** use synthetic data per pair, or real candles through your connection when "real history" is on.

## Not yet
- Non-USD-quoted pairs (USD/ZAR, USD/JPY) need currency conversion of P&L first.
- Broker swap (overnight financing) isn't simulated in demo.
- Pending orders, and stop-loss/take-profit placed on the broker side. TRADΞOS manages exits itself on each tick.
