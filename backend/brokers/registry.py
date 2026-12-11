"""venue + mode → configured adapter (engine never imports concrete adapters)."""

from __future__ import annotations

from brokers.base import BrokerAdapter, BrokerError
from brokers.paper import PaperBroker


def build_adapter(venue: str, mode: str, **kwargs) -> BrokerAdapter:
    """
    Resolve SIMULATED | SHADOW | LIVE.

    LIVE requires platform flags + credentials passed as kwargs
    (api_key, api_secret) from the engine after gate checks.
    """
    mode = (mode or "shadow").lower()
    venue = (venue or "paper").lower()

    if mode == "live":
        from django.conf import settings

        if not getattr(settings, "LIVE_TRADING_ENABLED", False):
            raise BrokerError(
                "Live trading is disabled (LIVE_TRADING_ENABLED=False).",
                code="live_disabled",
            )
        if not getattr(settings, "LEGAL_LIVE_APPROVED", False):
            raise BrokerError(
                "Live trading blocked until LEGAL_LIVE_APPROVED=True (legal review gate).",
                code="legal_gate",
            )
        if venue == "metatrader":
            from brokers.metatrader import MetaTraderLiveAdapter

            return MetaTraderLiveAdapter(**_metatrader_kwargs(kwargs))
        if venue == "binance_futures":
            from brokers.binance_futures_live import BinanceFuturesLiveAdapter

            return BinanceFuturesLiveAdapter(
                api_key=kwargs.get("api_key", ""),
                api_secret=kwargs.get("api_secret", ""),
                testnet=getattr(settings, "BINANCE_TESTNET", True),
                leverage=kwargs.get("leverage") or 1,
                stop_loss_pct=kwargs.get("stop_loss_pct"),
            )
        if venue == "binance":
            from brokers.binance_live import BinanceLiveAdapter

            return BinanceLiveAdapter(
                api_key=kwargs.get("api_key", ""),
                api_secret=kwargs.get("api_secret", ""),
                testnet=getattr(settings, "BINANCE_TESTNET", True),
            )
        if venue == "alpaca":
            from brokers.alpaca import AlpacaAdapter

            return AlpacaAdapter(
                api_key=kwargs.get("api_key", ""),
                api_secret=kwargs.get("api_secret", ""),
                paper=kwargs.get("paper", True),
            )
        if venue == "luno":
            from brokers.luno import LunoAdapter

            return LunoAdapter(
                api_key=kwargs.get("api_key", ""),
                api_secret=kwargs.get("api_secret", ""),
            )
        if venue == "ibkr":
            from brokers.ibkr import IBKRAdapter

            return IBKRAdapter(paper=kwargs.get("paper", True))
        raise BrokerError(f"Live adapter for {venue} is not available.", code="unknown_venue")

    if mode == "simulated" or venue in ("paper", "simulated"):
        return PaperBroker(market_data=_paper_market_data())

    if venue == "metatrader":
        from brokers.metatrader import ShadowMetaTraderAdapter

        return ShadowMetaTraderAdapter(**_metatrader_kwargs(kwargs))

    if venue == "binance_futures":
        from brokers.binance import ShadowBinanceFuturesAdapter

        return ShadowBinanceFuturesAdapter()

    if venue == "binance":
        from brokers.binance import ShadowBinanceAdapter

        return ShadowBinanceAdapter()

    if venue == "alpaca":
        from brokers.alpaca import AlpacaAdapter

        return AlpacaAdapter(paper=True)

    if venue == "luno":
        from brokers.luno import LunoAdapter

        return LunoAdapter()

    if venue == "ibkr":
        from brokers.ibkr import IBKRAdapter

        return IBKRAdapter(paper=True)

    raise BrokerError(f"Unknown venue: {venue}", code="unknown_venue")


def _metatrader_kwargs(kwargs: dict) -> dict:
    """Map stored credential fields (or server defaults) to MetaApi settings.

    Credential: api_key = MetaApi token, api_secret = MetaApi account ID,
    extra = {"region": ..., "symbol_suffix": ...}.
    """
    from django.conf import settings

    extra = kwargs.get("extra") or {}
    return {
        "token": kwargs.get("api_key") or getattr(settings, "METAAPI_TOKEN", ""),
        "account_id": kwargs.get("api_secret") or getattr(settings, "METAAPI_ACCOUNT_ID", ""),
        "region": extra.get("region") or getattr(settings, "METAAPI_REGION", "new-york"),
        "symbol_suffix": extra.get("symbol_suffix", ""),
    }


def _paper_market_data():
    """Real prices for paper/simulated bots (fills stay simulated).

    PAPER_MARKET_DATA: "binance" (default; public mainnet data, no keys) or ""
    for the fixed synthetic price. Off under tests so nothing hits the network.
    """
    from django.conf import settings

    if getattr(settings, "TESTING", False):
        return None
    source = (getattr(settings, "PAPER_MARKET_DATA", "binance") or "").lower()
    if source == "binance":
        from brokers.binance import BinancePublicAdapter

        return BinancePublicAdapter(testnet=False)
    return None

