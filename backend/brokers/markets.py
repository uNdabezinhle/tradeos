"""Curated market catalogue per venue (what the app offers in its pickers).

The catalogue is the single source for:
  * the ``GET /api/v1/markets/`` endpoint (bot wizard + backtest symbol pickers)
  * PaperBroker symbol specs and synthetic reference prices
  * per-symbol synthetic backtest series (different start price + seed)

Reference prices are rough anchors for paper/synthetic data only. They are
never used for shadow or live fills, which always use the venue's own quotes.
Live availability is checked separately against the venue (see
``bots.views.markets_list``), because exchanges add and delist pairs, and
Binance's testnet lists far fewer pairs than mainnet.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from decimal import Decimal

from brokers.base import SymbolSpec


@dataclass(frozen=True)
class Market:
    symbol: str  # BASE/QUOTE, the app's canonical form
    name: str
    category: str
    ref_price: Decimal  # paper/synthetic anchor only
    min_notional: Decimal = Decimal("10")
    venue_symbol: str | None = None  # broker name when not BASE+QUOTE (e.g. US30)

    @property
    def base(self) -> str:
        return self.symbol.split("/")[0]

    @property
    def quote(self) -> str:
        return self.symbol.split("/")[1]

    @property
    def step_size(self) -> Decimal:
        """Quantity step worth roughly 1 cent to 10 cents of the quote currency."""
        exp = math.floor(math.log10(float(Decimal("0.1") / self.ref_price)))
        exp = min(exp, 0)  # whole units at most for cheap assets
        return Decimal(1).scaleb(exp)

    def spec(self) -> SymbolSpec:
        return SymbolSpec(
            symbol=self.symbol,
            base=self.base,
            quote=self.quote,
            min_quantity=self.step_size,
            step_size=self.step_size,
            min_notional=self.min_notional,
        )

    def as_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "base": self.base,
            "quote": self.quote,
            "name": self.name,
            "category": self.category,
        }


def _m(symbol: str, name: str, category: str, price: str, min_notional: str = "10",
       venue_symbol: str | None = None) -> Market:
    return Market(symbol, name, category, Decimal(price), Decimal(min_notional), venue_symbol)


# --- Crypto vs USDT (Binance spot; also used for paper) ---------------------
_CRYPTO_USDT = [
    _m("BTC/USDT", "Bitcoin", "Majors", "90000"),
    _m("ETH/USDT", "Ethereum", "Majors", "3200"),
    _m("BNB/USDT", "BNB", "Majors", "900"),
    _m("SOL/USDT", "Solana", "Majors", "180"),
    _m("XRP/USDT", "XRP", "Majors", "2.2"),
    _m("ADA/USDT", "Cardano", "Large caps", "0.7"),
    _m("DOGE/USDT", "Dogecoin", "Large caps", "0.2"),
    _m("TRX/USDT", "TRON", "Large caps", "0.28"),
    _m("AVAX/USDT", "Avalanche", "Large caps", "30"),
    _m("DOT/USDT", "Polkadot", "Large caps", "6"),
    _m("LINK/USDT", "Chainlink", "Large caps", "18"),
    _m("LTC/USDT", "Litecoin", "Large caps", "100"),
    _m("BCH/USDT", "Bitcoin Cash", "Large caps", "450"),
    _m("XLM/USDT", "Stellar", "Large caps", "0.35"),
    _m("TON/USDT", "Toncoin", "Large caps", "4"),
    _m("SUI/USDT", "Sui", "Large caps", "3"),
    _m("NEAR/USDT", "NEAR Protocol", "Large caps", "4"),
    _m("ATOM/USDT", "Cosmos", "Large caps", "7"),
    _m("APT/USDT", "Aptos", "Large caps", "8"),
    _m("ICP/USDT", "Internet Computer", "Large caps", "8"),
    _m("FIL/USDT", "Filecoin", "Large caps", "4"),
    _m("UNI/USDT", "Uniswap", "DeFi", "9"),
    _m("AAVE/USDT", "Aave", "DeFi", "250"),
    _m("INJ/USDT", "Injective", "DeFi", "20"),
    _m("ARB/USDT", "Arbitrum", "Layer 2", "0.6"),
    _m("OP/USDT", "Optimism", "Layer 2", "1.2"),
    _m("POL/USDT", "Polygon (POL)", "Layer 2", "0.4"),
    _m("SHIB/USDT", "Shiba Inu", "Meme", "0.00002"),
    _m("PEPE/USDT", "Pepe", "Meme", "0.00001"),
    _m("PAXG/USDT", "PAX Gold (1 oz gold)", "Tokenised gold", "3300"),
]

# --- USDⓈ-M perpetual futures (Binance futures): long and short ------------
_PERPS = [m for m in _CRYPTO_USDT if m.base in {
    "BTC", "ETH", "BNB", "SOL", "XRP", "ADA", "DOGE", "TRX", "AVAX", "DOT", "LINK",
    "LTC", "BCH", "SUI", "NEAR", "APT", "UNI", "AAVE", "ARB", "OP", "PAXG",
}]

# --- Crypto vs ZAR (Luno) -----------------------------------------------------
_CRYPTO_ZAR = [
    _m("BTC/ZAR", "Bitcoin", "Majors", "1600000", "50"),
    _m("ETH/ZAR", "Ethereum", "Majors", "57000", "50"),
    _m("XRP/ZAR", "XRP", "Majors", "40", "50"),
    _m("SOL/ZAR", "Solana", "Majors", "3200", "50"),
    _m("LTC/ZAR", "Litecoin", "Large caps", "1800", "50"),
    _m("BCH/ZAR", "Bitcoin Cash", "Large caps", "8000", "50"),
    _m("ADA/ZAR", "Cardano", "Large caps", "12", "50"),
    _m("LINK/ZAR", "Chainlink", "Large caps", "320", "50"),
    _m("USDT/ZAR", "Tether", "Stablecoins", "18", "50"),
    _m("USDC/ZAR", "USD Coin", "Stablecoins", "18", "50"),
]

# --- US stocks, ETFs and crypto (Alpaca) -------------------------------------
_US_STOCKS = [
    _m("AAPL/USD", "Apple", "US stocks", "230", "1"),
    _m("MSFT/USD", "Microsoft", "US stocks", "450", "1"),
    _m("NVDA/USD", "NVIDIA", "US stocks", "140", "1"),
    _m("AMZN/USD", "Amazon", "US stocks", "210", "1"),
    _m("GOOGL/USD", "Alphabet", "US stocks", "180", "1"),
    _m("META/USD", "Meta Platforms", "US stocks", "600", "1"),
    _m("TSLA/USD", "Tesla", "US stocks", "300", "1"),
]
_US_ETFS = [
    _m("SPY/USD", "S&P 500 ETF", "ETFs", "600", "1"),
    _m("QQQ/USD", "Nasdaq-100 ETF", "ETFs", "520", "1"),
    _m("VTI/USD", "Total US Market ETF", "ETFs", "300", "1"),
    _m("IWM/USD", "Russell 2000 ETF", "ETFs", "230", "1"),
    _m("TLT/USD", "20+ Yr Treasury ETF", "ETFs", "90", "1"),
    _m("GLD/USD", "Gold ETF", "Commodity ETFs", "300", "1"),
    _m("SLV/USD", "Silver ETF", "Commodity ETFs", "30", "1"),
    _m("USO/USD", "US Oil Fund", "Commodity ETFs", "75", "1"),
    _m("UNG/USD", "US Natural Gas Fund", "Commodity ETFs", "15", "1"),
    _m("DBA/USD", "Agriculture Fund", "Commodity ETFs", "26", "1"),
]
# Funds that rise when the index falls: a simple way to profit from drops
# without short selling (they drift from the index over long holds).
_INVERSE_ETFS = [
    _m("SH/USD", "Short S&P 500 (inverse)", "Inverse ETFs", "40", "1"),
    _m("PSQ/USD", "Short Nasdaq-100 (inverse)", "Inverse ETFs", "35", "1"),
    _m("DOG/USD", "Short Dow 30 (inverse)", "Inverse ETFs", "26", "1"),
    _m("RWM/USD", "Short Russell 2000 (inverse)", "Inverse ETFs", "18", "1"),
]
_CRYPTO_USD = [
    _m("BTC/USD", "Bitcoin", "Crypto", "90000", "1"),
    _m("ETH/USD", "Ethereum", "Crypto", "3200", "1"),
    _m("SOL/USD", "Solana", "Crypto", "180", "1"),
]

# --- Forex (IBKR) -------------------------------------------------------------
_FOREX = [
    _m("EUR/USD", "Euro / US Dollar", "Forex", "1.08", "1"),
    _m("GBP/USD", "Pound / US Dollar", "Forex", "1.27", "1"),
    _m("USD/JPY", "US Dollar / Yen", "Forex", "150", "1"),
    _m("USD/ZAR", "US Dollar / Rand", "Forex", "18", "1"),
    _m("EUR/ZAR", "Euro / Rand", "Forex", "19.5", "1"),
]

# --- MetaTrader 4/5 via MetaApi: forex, metals, energy, indices (CFDs) -------
# USD-quoted only: P&L lands in the quote currency and the wallet is USD.
# Broker symbol names vary; users set a suffix (e.g. ".m") on their credential.
_METATRADER = [
    _m("EUR/USD", "Euro / US Dollar", "Forex", "1.08", "1"),
    _m("GBP/USD", "Pound / US Dollar", "Forex", "1.27", "1"),
    _m("AUD/USD", "Australian Dollar / US Dollar", "Forex", "0.66", "1"),
    _m("NZD/USD", "NZ Dollar / US Dollar", "Forex", "0.6", "1"),
    _m("XAU/USD", "Gold (spot)", "Metals", "3300", "1"),
    _m("XAG/USD", "Silver (spot)", "Metals", "38", "1"),
    _m("WTI/USD", "US crude oil (WTI)", "Energy", "70", "1", venue_symbol="USOIL"),
    _m("BRENT/USD", "Brent crude oil", "Energy", "74", "1", venue_symbol="UKOIL"),
    _m("US30/USD", "Dow Jones 30", "Indices", "44000", "1", venue_symbol="US30"),
    _m("NAS100/USD", "Nasdaq 100", "Indices", "21000", "1", venue_symbol="NAS100"),
    _m("SPX500/USD", "S&P 500", "Indices", "6000", "1", venue_symbol="US500"),
    _m("BTC/USD", "Bitcoin (CFD)", "Crypto CFDs", "90000", "1"),
    _m("ETH/USD", "Ethereum (CFD)", "Crypto CFDs", "3200", "1"),
]

CATALOGUE: dict[str, list[Market]] = {
    "paper": _CRYPTO_USDT,
    "binance": _CRYPTO_USDT,
    "binance_futures": _PERPS,
    "luno": _CRYPTO_ZAR,
    "alpaca": _US_STOCKS + _US_ETFS + _INVERSE_ETFS + _CRYPTO_USD,
    "ibkr": _US_STOCKS + _US_ETFS + _INVERSE_ETFS + _FOREX,
    "metatrader": _METATRADER,
}

# Venues where bots may hold negative positions (short) and use leverage.
SHORT_VENUES = {"binance_futures", "paper", "metatrader"}
LEVERAGE_VENUES = {"binance_futures", "metatrader"}
# Rough round-trip trading cost (fees both sides + typical spread), in percent.
# Scalping targets must clear this by a margin or the fees eat the edge.
ROUND_TRIP_COST_PCT = {
    "paper": Decimal("0.2"),
    "binance": Decimal("0.2"),
    "binance_futures": Decimal("0.1"),
    "luno": Decimal("0.2"),
    "alpaca": Decimal("0.05"),
    "ibkr": Decimal("0.05"),
    "metatrader": Decimal("0.03"),
}
SCALP_INTERVALS = {"1m", "5m"}
SCALP_MIN_EDGE_MULTIPLE = Decimal("2")  # take-profit ≥ 2× round-trip cost
ALLOWED_INTERVALS = ("1m", "5m", "15m", "1h", "4h", "1d")

# Venues whose market data needs the user's own credentials (no public feed).
CREDENTIAL_DATA_VENUES = {"metatrader"}
MAX_LEVERAGE = 5

VENUE_LABELS = {
    "paper": "Paper (real prices, simulated fills)",
    "binance": "Binance (shadow data)",
    "binance_futures": "Binance futures (long & short)",
    "metatrader": "MetaTrader 4/5 (forex, gold, indices)",
    "luno": "Luno (ZAR)",
    "alpaca": "Alpaca (US stocks & ETFs)",
    "ibkr": "Interactive Brokers",
}


def markets_for(venue: str) -> list[Market]:
    return list(CATALOGUE.get(venue, []))


def find_market(symbol: str, venue: str | None = None) -> Market | None:
    venues = [venue] if venue else list(CATALOGUE)
    for v in venues:
        for m in CATALOGUE.get(v, []):
            if m.symbol == symbol:
                return m
    return None


def reference_price(symbol: str) -> Decimal | None:
    m = find_market(symbol)
    return m.ref_price if m else None


def synthetic_seed(symbol: str) -> int:
    """Stable per-symbol seed so each pair gets its own synthetic history."""
    if symbol == "BTC/USDT":
        return 42  # keep the historical default series unchanged
    return int(hashlib.sha256(symbol.encode()).hexdigest()[:8], 16)


def synthetic_start_price(symbol: str) -> Decimal:
    if symbol == "BTC/USDT":
        return Decimal("50000")  # historical default
    return reference_price(symbol) or Decimal("50000")
