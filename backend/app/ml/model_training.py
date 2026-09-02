"""
Model Training Service for Supply Chain ML Models.

Trains regression and classification models with deterministic random seeds.
"""
import numpy as np
import pandas as pd
import pickle
import os
from typing import Dict, Any, Tuple
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_absolute_error, mean_squared_error, precision_score, recall_score, roc_auc_score

# Import models
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier

from app.ml.synthetic_data import generate_synthetic_historical_data
from app.ml.feature_engineering import prepare_training_data


# Model storage directory
MODEL_DIR = os.path.join(os.path.dirname(__file__), "saved_models")


class ModelTrainer:
    """
    Trains and stores ML models for inventory arrival prediction.
    Uses deterministic random seeds for reproducibility.
    """

    def __init__(self, random_seed: int = 42):
        self.random_seed = random_seed
        self.regression_models = {}
        self.classification_models = {}
        self.metrics = {}
        self.best_regression_model = None
        self.best_classification_model = None

    def train(
        self,
        n_samples: int = 1000,
        test_size: float = 0.2,
    ) -> Dict[str, Any]:
        """
        Train all models and return metrics.

        Args:
            n_samples: Number of synthetic samples to generate
            test_size: Test set size ratio

        Returns:
            Dictionary of training metrics
        """
        # Generate synthetic data
        df = generate_synthetic_historical_data(
            n_samples=n_samples,
            random_seed=self.random_seed,
        )

        # Prepare features and targets
        X, y_reg, y_clf = prepare_training_data(df)

        # Split data
        X_train, X_test, y_reg_train, y_reg_test, y_clf_train, y_clf_test = train_test_split(
            X, y_reg, y_clf,
            test_size=test_size,
            random_state=self.random_seed,
        )

        # Train regression models
        reg_metrics = self._train_regression_models(X_train, X_test, y_reg_train, y_reg_test)

        # Train classification models
        clf_metrics = self._train_classification_models(X_train, X_test, y_clf_train, y_clf_test)

        # Select best models
        self._select_best_models(reg_metrics, clf_metrics)

        return {
            "regression_metrics": reg_metrics,
            "classification_metrics": clf_metrics,
            "best_regression_model": self.best_regression_model.__class__.__name__,
            "best_classification_model": self.best_classification_model.__class__.__name__,
            "data_label": "SYNTHETIC DATA",
            "n_samples": n_samples,
            "random_seed": self.random_seed,
        }

    def _train_regression_models(
        self,
        X_train: pd.DataFrame,
        X_test: pd.DataFrame,
        y_train: pd.Series,
        y_test: pd.Series,
    ) -> Dict[str, Dict[str, float]]:
        """Train regression models and return metrics."""
        models = {
            "HistGradientBoosting": HistGradientBoostingRegressor(
                random_state=self.random_seed,
                max_iter=100,
            ),
            "RandomForest": RandomForestRegressor(
                n_estimators=100,
                random_state=self.random_seed,
                n_jobs=-1,
            ),
        }

        metrics = {}
        for name, model in models.items():
            model.fit(X_train, y_train)
            y_pred = model.predict(X_test)

            mae = mean_absolute_error(y_test, y_pred)
            rmse = np.sqrt(mean_squared_error(y_test, y_pred))

            metrics[name] = {
                "MAE": round(mae, 4),
                "RMSE": round(rmse, 4),
            }
            self.regression_models[name] = model

        return metrics

    def _train_classification_models(
        self,
        X_train: pd.DataFrame,
        X_test: pd.DataFrame,
        y_train: pd.Series,
        y_test: pd.Series,
    ) -> Dict[str, Dict[str, float]]:
        """Train classification models and return metrics."""
        models = {
            "HistGradientBoosting": HistGradientBoostingClassifier(
                random_state=self.random_seed,
                max_iter=100,
            ),
            "RandomForest": RandomForestClassifier(
                n_estimators=100,
                random_state=self.random_seed,
                n_jobs=-1,
            ),
        }

        metrics = {}
        for name, model in models.items():
            model.fit(X_train, y_train)
            y_pred = model.predict(X_test)
            y_proba = model.predict_proba(X_test)[:, 1]

            precision = precision_score(y_test, y_pred, zero_division=0)
            recall = recall_score(y_test, y_pred, zero_division=0)
            try:
                roc_auc = roc_auc_score(y_test, y_proba)
            except ValueError:
                roc_auc = 0.5

            metrics[name] = {
                "Precision": round(precision, 4),
                "Recall": round(recall, 4),
                "ROC-AUC": round(roc_auc, 4),
            }
            self.classification_models[name] = model

        return metrics

    def _select_best_models(
        self,
        reg_metrics: Dict[str, Dict[str, float]],
        clf_metrics: Dict[str, Dict[str, float]],
    ):
        """Select best models based on metrics."""
        # Best regression: lowest RMSE
        best_reg_name = min(reg_metrics, key=lambda k: reg_metrics[k]["RMSE"])
        self.best_regression_model = self.regression_models[best_reg_name]

        # Best classification: highest ROC-AUC
        best_clf_name = max(clf_metrics, key=lambda k: clf_metrics[k]["ROC-AUC"])
        self.best_classification_model = self.classification_models[best_clf_name]

    def save_models(self, prefix: str = "supply_chain"):
        """Save trained models to disk."""
        os.makedirs(MODEL_DIR, exist_ok=True)

        reg_path = os.path.join(MODEL_DIR, f"{prefix}_regression.pkl")
        clf_path = os.path.join(MODEL_DIR, f"{prefix}_classification.pkl")

        with open(reg_path, "wb") as f:
            pickle.dump(self.best_regression_model, f)

        with open(clf_path, "wb") as f:
            pickle.dump(self.best_classification_model, f)

        return {"regression_path": reg_path, "classification_path": clf_path}

    def load_models(self, prefix: str = "supply_chain"):
        """Load trained models from disk."""
        reg_path = os.path.join(MODEL_DIR, f"{prefix}_regression.pkl")
        clf_path = os.path.join(MODEL_DIR, f"{prefix}_classification.pkl")

        with open(reg_path, "rb") as f:
            self.best_regression_model = pickle.load(f)

        with open(clf_path, "rb") as f:
            self.best_classification_model = pickle.load(f)


# Global model instance
_model_trainer = None


def get_model_trainer() -> ModelTrainer:
    """Get or create the global model trainer."""
    global _model_trainer
    if _model_trainer is None:
        _model_trainer = ModelTrainer()
    return _model_trainer


def train_models(n_samples: int = 1000) -> Dict[str, Any]:
    """Train models and save them."""
    trainer = get_model_trainer()
    metrics = trainer.train(n_samples=n_samples)
    trainer.save_models()
    return metrics


def load_trained_models():
    """Load trained models from disk."""
    trainer = get_model_trainer()
    trainer.load_models()
    return trainer
