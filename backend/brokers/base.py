"""BrokerAdapter contract — the venue extension point (FR-050)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any


class BrokerError(Exception):
    """All venue failures wrap here — never raise raw vendor exceptions (FR-051)."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        retry_after: float | None = None,
        code: str | None = None,
    ):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after
        self.code = code


class OrderSide(StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderType(StrEnum):
    MARKET = "market"
    LIMIT = "limit"


@dataclass(frozen=True)
class SymbolSpec:
    symbol: str  # BASE/QUOTE normalised
    base: str
    quote: str
    min_quantity: Decimal
    step_size: Decimal
    min_notional: Decimal


@dataclass(frozen=True)
class Quote:
    symbol: str
    bid: Decimal
    ask: Decimal
    ts: int

    @property
    def mid(self) -> Decimal:
        return (self.bid + self.ask) / Decimal("2")

    @property
    def spread(self) -> Decimal:
        return self.ask - self.bid


@dataclass(frozen=True)
class Candle:
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    ts: int


@dataclass(frozen=True)
class OrderResult:
    client_order_id: str
    venue_order_id: str
    symbol: str
    side: OrderSide
    quantity: Decimal
    price: Decimal
    fee: Decimal
    fee_asset: str
    status: str  # filled | rejected | open
    raw: dict[str, Any] | None = None


class BrokerAdapter(ABC):
    venue: str

    @abstractmethod
    async def get_symbols(self) -> list[SymbolSpec]:
        ...

    @abstractmethod
    async def get_quote(self, symbol: str) -> Quote:
        ...

    @abstractmethod
    async def get_candles(
        self, symbol: str, interval: str, limit: int = 200
    ) -> list[Candle]:
        ...

    @abstractmethod
    async def get_balances(self) -> dict[str, Decimal]:
        ...

    @abstractmethod
    async def place_order(
        self,
        *,
        symbol: str,
        side: OrderSide,
        quantity: Decimal,
        client_order_id: str,
        order_type: OrderType = OrderType.MARKET,
    ) -> OrderResult:
        ...

    @abstractmethod
    async def cancel_order(self, venue_order_id: str) -> None:
        ...

    @abstractmethod
    async def get_order(self, client_order_id: str) -> OrderResult | None:
        ...

    def enforce_rules(
        self, spec: SymbolSpec, quantity: Decimal, price: Decimal
    ) -> Decimal:
        """Quantise quantity to step size; raise if below min qty/notional."""
        if quantity < spec.min_quantity:
            raise BrokerError(
                f"Quantity {quantity} below minimum {spec.min_quantity}",
                code="min_quantity",
            )
        steps = (quantity / spec.step_size).to_integral_value(rounding="ROUND_DOWN")
        qty = steps * spec.step_size
        if qty < spec.min_quantity:
            raise BrokerError(
                f"Quantised quantity {qty} below minimum {spec.min_quantity}",
                code="min_quantity",
            )
        notional = qty * price
        if notional < spec.min_notional:
            raise BrokerError(
                f"Notional {notional} below minimum {spec.min_notional}",
                code="min_notional",
            )
        return qty
