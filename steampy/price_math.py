import math
from dataclasses import dataclass

NO_FEE_RATE = 1e-5


@dataclass(frozen=True)
class Fee:
    rate: float
    cap: int


@dataclass(frozen=True)
class WalletPriceValues:
    currency: int
    market_minimum: int
    price_step: int


@dataclass(frozen=True)
class PriceMath:
    wallet: WalletPriceValues
    game_fee: Fee
    steam_fee: Fee

    def _round(self, cents: int, *, up: bool) -> int:
        if cents <= self.wallet.market_minimum:
            return self.wallet.market_minimum
        steps = cents / self.wallet.price_step
        whole_steps = math.ceil(steps) if up else math.floor(steps + 0.5)
        return max(whole_steps, 1) * self.wallet.price_step

    def valid_price(self, cents: int) -> int:
        return self._round(cents, up=False)

    def _fee(self, base: int, fee: Fee) -> int:
        if fee.rate <= NO_FEE_RATE:
            return 0
        amount = self.valid_price(math.trunc(base * fee.rate))
        if fee.cap > 0 and amount >= fee.cap:
            return fee.cap
        return amount

    def buyer_price(self, received: int) -> int:
        base = self._round(received, up=True) if received else 0
        return base + self._fee(base, self.game_fee) + self._fee(base, self.steam_fee)

    @property
    def min_buyer_price(self) -> int:
        return self.buyer_price(self.wallet.market_minimum)

    def amount_received(self, buyer: int) -> int:
        lo, hi = 0, max(buyer // self.wallet.price_step, 0)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.buyer_price(mid * self.wallet.price_step) <= buyer:
                lo = mid
            else:
                hi = mid - 1
        return max(lo * self.wallet.price_step, self.wallet.market_minimum)
