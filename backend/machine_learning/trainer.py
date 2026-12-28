from sklearn.model_selection import TimeSeriesSplit

from backend.machine_learning.evaluation import evaluate_classifier
from backend.machine_learning.models import (
    create_logistic_regression,
    create_random_forest,
)


class ModelTrainer:
    """Train and evaluate models using chronological market data."""

    def __init__(self, test_fraction: float = 0.2):
        if not 0 < test_fraction < 0.5:
            raise ValueError("Invalid test fraction.")

        self.test_fraction = test_fraction

    def train_and_compare(self, X, y) -> dict:
        if len(X) < 100:
            raise ValueError(
                "At least 100 observations are required."
            )

        split = int(len(X) * (1 - self.test_fraction))

        X_train = X.iloc[:split]
        X_test = X.iloc[split:]

        y_train = y.iloc[:split]
        y_test = y.iloc[split:]

        models = {
            "logistic_regression": create_logistic_regression(),
            "random_forest": create_random_forest(),
        }

        results = {}

        for name, model in models.items():
            model.fit(X_train, y_train)

            results[name] = {
                "model": model,
                "metrics": evaluate_classifier(
                    model,
                    X_test,
                    y_test,
                ),
            }

        return results

    def walk_forward_scores(
        self,
        model,
        X,
        y,
        splits: int = 5,
    ) -> list[float]:
        tscv = TimeSeriesSplit(n_splits=splits)

        scores = []

        for train_index, test_index in tscv.split(X):
            X_train = X.iloc[train_index]
            X_test = X.iloc[test_index]

            y_train = y.iloc[train_index]
            y_test = y.iloc[test_index]

            model.fit(X_train, y_train)

            scores.append(
                float(model.score(X_test, y_test))
            )

        return scores