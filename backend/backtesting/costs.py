from dataclasses import dataclass


@dataclass(frozen=True)
class CostConfiguration:
    """Illustrative Indian equity trading cost settings."""

    brokerage_rate: float = 0.0003
    brokerage_cap: float = 20.0

    stt_rate: float = 0.001
    exchange_rate: float = 0.00003
    sebi_rate: float = 0.000001
    stamp_duty_rate: float = 0.00015
    gst_rate: float = 0.18

    slippage_rate: float = 0.0005


class TradingCostCalculator:
    """Calculate estimated transaction costs and slippage."""

    def __init__(self, config: CostConfiguration | None = None):
        self.config = config or CostConfiguration()

    def buy_cost(self, buy_value: float) -> float:
        """Calculate estimated buy-side charges."""

        brokerage = min(
            buy_value * self.config.brokerage_rate,
            self.config.brokerage_cap,
        )

        exchange = buy_value * self.config.exchange_rate
        sebi = buy_value * self.config.sebi_rate
        stamp = buy_value * self.config.stamp_duty_rate

        gst = (
            brokerage + exchange + sebi
        ) * self.config.gst_rate

        return brokerage + exchange + sebi + stamp + gst

    def sell_cost(self, sell_value: float) -> float:
        """Calculate estimated sell-side charges."""

        brokerage = min(
            sell_value * self.config.brokerage_rate,
            self.config.brokerage_cap,
        )

        stt = sell_value * self.config.stt_rate
        exchange = sell_value * self.config.exchange_rate
        sebi = sell_value * self.config.sebi_rate

        gst = (
            brokerage + exchange + sebi
        ) * self.config.gst_rate

        return brokerage + stt + exchange + sebi + gst

    def calculate(
        self,
        buy_value: float,
        sell_value: float,
    ) -> float:
        """Calculate total estimated round-trip charges."""

        return (
            self.buy_cost(buy_value)
            + self.sell_cost(sell_value)
        )

    def apply_slippage(
        self,
        price: float,
        side: str,
    ) -> float:
        """Adjust simulated execution price for slippage."""

        if price <= 0:
            raise ValueError("Price must be positive.")

        if side == "BUY":
            return price * (1 + self.config.slippage_rate)

        if side == "SELL":
            return price * (1 - self.config.slippage_rate)

        raise ValueError("Side must be BUY or SELL.")