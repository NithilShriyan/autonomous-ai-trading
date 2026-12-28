from sqlalchemy.orm import Session

from backend.trade_memory.loss_analysis import LossAnalysisEngine
from backend.trade_memory.repository import TradeMemoryRepository
from backend.trade_memory.similarity import SimilarTradeFinder


class TradeMemoryEngine:
    """Coordinate trade storage, retrieval, and learning analysis."""

    def __init__(self, session: Session):
        self.repository = TradeMemoryRepository(session)
        self.similarity = SimilarTradeFinder()
        self.loss_analysis = LossAnalysisEngine()

    def remember_trade(
        self,
        trade_data: dict,
        indicator_values: dict,
        market_regime: str,
    ):
        return self.repository.save_trade(
            trade_data,
            indicator_values,
            market_regime,
        )

    def find_similar_trades(
        self,
        current_features: dict,
        market_regime: str,
        limit: int = 5,
    ):
        trades = self.repository.get_all_trades()

        return self.similarity.find_similar(
            trades,
            current_features,
            market_regime,
            limit,
        )

    def generate_learning_report(self) -> dict:
        trades = self.repository.get_all_trades()

        analysis = self.loss_analysis.analyze(trades)

        recommendations = []

        if analysis["loss_rate"] > 0.6:
            recommendations.append(
                "Review strategy performance and "
                "transaction costs before further testing."
            )

        return {
            "analysis": analysis,
            "recommendations": recommendations,
        }