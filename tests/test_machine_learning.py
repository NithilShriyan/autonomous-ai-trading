import numpy as np
import pandas as pd
import pytest

from backend.machine_learning.features import (
    FEATURE_COLUMNS,
    create_features,
)
from backend.machine_learning.models import (
    create_logistic_regression,
    create_random_forest,
)
from backend.machine_learning.trainer import ModelTrainer
from backend.machine_learning.predictor import ModelPredictor


@pytest.fixture
def ml_data():
    count = 250

    rng = np.random.default_rng(42)

    data = pd.DataFrame(
        rng.normal(size=(count, len(FEATURE_COLUMNS))),
        columns=FEATURE_COLUMNS,
    )

    data["close"] = (
        100
        + np.cumsum(rng.normal(size=count))
    )

    return data


def test_feature_generation(ml_data):
    X, y = create_features(ml_data)

    assert len(X) == len(y)
    assert len(X) == 247


def test_invalid_horizon(ml_data):
    with pytest.raises(ValueError):
        create_features(
            ml_data,
            prediction_horizon=0,
        )


def test_logistic_model():
    model = create_logistic_regression()

    assert model is not None


def test_random_forest_model():
    model = create_random_forest()

    assert model is not None


def test_model_training(ml_data):
    X, y = create_features(ml_data)

    trainer = ModelTrainer()

    results = trainer.train_and_compare(X, y)

    assert "logistic_regression" in results
    assert "random_forest" in results


def test_walk_forward_validation(ml_data):
    X, y = create_features(ml_data)

    trainer = ModelTrainer()

    scores = trainer.walk_forward_scores(
        create_random_forest(),
        X,
        y,
        splits=3,
    )

    assert len(scores) == 3


def test_probability_prediction(ml_data):
    X, y = create_features(ml_data)

    model = create_random_forest()
    model.fit(X.iloc[:200], y.iloc[:200])

    predictor = ModelPredictor(model)

    probabilities = predictor.predict_probability(
        X.iloc[200:]
    )

    assert len(probabilities) == len(X.iloc[200:])

    assert all(
        0 <= probability <= 1
        for probability in probabilities
    )
