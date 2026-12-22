"""Train the XGBoost model (notebook 06)."""
import pandas as pd
from xgboost import XGBClassifier


def train_model(X: pd.DataFrame, y: pd.Series, parameters: dict) -> XGBClassifier:
    return XGBClassifier(**parameters).fit(X, y)
