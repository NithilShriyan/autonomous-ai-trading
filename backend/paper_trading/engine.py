from datetime import datetime, timezone
from decimal import Decimal

from backend.backtesting.costs import TradingCostCalculator
from backend.paper_trading.models import (
    PaperAccount,
    PaperPosition,
    PaperTrade,
)
from backend.risk_management.engine import RiskManagementEngine
from backend.risk_management.models import TradeRequest


class PaperTradingEngine:
    """Simulate long-only trading without broker connectivity."""

    def __init__(
        self,
        initial_capital: Decimal = Decimal("5000"),
    ):
        if initial_capital <= 0:
            raise ValueError("Initial capital must be positive.")

        self.account = PaperAccount(
            initial_capital=initial_capital,
            cash=initial_capital,
        )

        self.risk_engine = RiskManagementEngine()
        self.costs = TradingCostCalculator()

    def buy(
        self,
        order_id: str,
        symbol: str,
        market_price: Decimal,
        stop_loss: Decimal,
    ) -> dict:

        if order_id in self.account.processed_order_ids:
            return {
                "status": "REJECTED",
                "reason": "DUPLICATE_ORDER",
            }

        if symbol in self.account.positions:
            return {
                "status": "REJECTED",
                "reason": "POSITION_ALREADY_OPEN",
            }

        fill_price = Decimal(
            str(
                self.costs.apply_slippage(
                    float(market_price),
                    "BUY",
                )
            )
        )

        request = TradeRequest(
            order_id=order_id,
            symbol=symbol,
            entry_price=fill_price,
            stop_loss=stop_loss,
            available_cash=self.account.cash,
            account_equity=self.equity({}),
            daily_realized_pnl=self.daily_realized_pnl(),
            open_positions=len(self.account.positions),
        )

        decision = self.risk_engine.evaluate(request)

        if not decision.approved:
            return {
                "status": "REJECTED",
                "reason": decision.reason,
            }

        quantity = decision.quantity
        trade_value = fill_price * quantity

        entry_cost = Decimal(
            str(self.costs.buy_cost(float(trade_value)))
        )

        while quantity > 0 and trade_value + entry_cost > self.account.cash:
            quantity -= 1
            trade_value = fill_price * quantity
            entry_cost = Decimal(
                str(self.costs.buy_cost(float(trade_value)))
            )

        if quantity <= 0:
            self.risk_engine.release_order_id(order_id)
            return {
                "status": "REJECTED",
                "reason": "INSUFFICIENT_FUNDS_AFTER_COSTS",
            }

        self.account.cash -= trade_value + entry_cost

        self.account.positions[symbol] = PaperPosition(
            symbol=symbol,
            quantity=quantity,
            entry_price=fill_price,
            entry_time=datetime.now(timezone.utc),
            entry_cost=entry_cost,
        )

        self.account.processed_order_ids.add(order_id)

        return {
            "status": "FILLED",
            "side": "BUY",
            "symbol": symbol,
            "quantity": quantity,
            "fill_price": str(fill_price),
        }

    def sell(
        self,
        order_id: str,
        symbol: str,
        market_price: Decimal,
        reason: str = "STRATEGY_EXIT",
    ) -> dict:

        if order_id in self.account.processed_order_ids:
            return {
                "status": "REJECTED",
                "reason": "DUPLICATE_ORDER",
            }

        if symbol not in self.account.positions:
            return {
                "status": "REJECTED",
                "reason": "NO_OPEN_POSITION",
            }

        position = self.account.positions[symbol]

        fill_price = Decimal(
            str(
                self.costs.apply_slippage(
                    float(market_price),
                    "SELL",
                )
            )
        )

        sell_value = fill_price * position.quantity

        exit_cost = Decimal(
            str(self.costs.sell_cost(float(sell_value)))
        )

        self.account.cash += sell_value - exit_cost

        gross_pnl = (
            fill_price - position.entry_price
        ) * position.quantity

        total_costs = position.entry_cost + exit_cost
        net_pnl = gross_pnl - total_costs

        trade = PaperTrade(
            symbol=symbol,
            quantity=position.quantity,
            entry_price=position.entry_price,
            exit_price=fill_price,
            entry_time=position.entry_time,
            exit_time=datetime.now(timezone.utc),
            gross_pnl=gross_pnl,
            trading_costs=total_costs,
            net_pnl=net_pnl,
            exit_reason=reason,
        )

        self.account.closed_trades.append(trade)

        del self.account.positions[symbol]
        self.account.processed_order_ids.add(order_id)

        return {
            "status": "FILLED",
            "side": "SELL",
            "symbol": symbol,
            "quantity": trade.quantity,
            "net_pnl": str(net_pnl),
        }

    def equity(self, prices: dict[str, Decimal]) -> Decimal:
        total = self.account.cash

        for symbol, position in self.account.positions.items():
            price = prices.get(symbol, position.entry_price)
            total += price * position.quantity

        return total

    def daily_realized_pnl(self) -> Decimal:
        today = datetime.now(timezone.utc).date()

        return sum(
            (
                trade.net_pnl
                for trade in self.account.closed_trades
                if trade.exit_time.date() == today
            ),
            Decimal("0"),
        )