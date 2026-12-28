import pandas as pd


class ModelPredictor:
    """Generate probability estimates from a trained ML model."""

    def __init__(self, model):
        self.model = model

    def predict_probability(
        self,
        features: pd.DataFrame,
    ) -> list[float]:
        """Return the predicted probability of class 1."""

        probabilities = self.model.predict_proba(
            features
        )[:, 1]

        return [
            float(value)
            for value in probabilities
        ]