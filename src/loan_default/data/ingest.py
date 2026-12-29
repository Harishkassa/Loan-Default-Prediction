"""Load the raw CSV, rename columns and tidy text values (notebook 01)."""
from pathlib import Path

import pandas as pd

from loan_default.constants import RAW_COLUMN_NAMES


def load_raw(path: str | Path) -> pd.DataFrame:
    """Read the raw CSV and return it with renamed columns and tidy text. The file is not changed."""
    return normalise_text(rename_columns(pd.read_csv(path)))


def rename_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Rename the dataset's own column names to the project's names."""
    missing = [name for name in RAW_COLUMN_NAMES if name not in df.columns]
    if missing:
        raise ValueError(f"Raw data is missing columns: {', '.join(missing)}")
    return df.rename(columns=RAW_COLUMN_NAMES)


def normalise_text(df: pd.DataFrame) -> pd.DataFrame:
    """Write text values as in "Rent" and "Debtconsolidation", with underscores for spaces."""
    df = df.copy()
    for column in df.select_dtypes("object"):
        df[column] = df[column].str.capitalize().str.replace(" ", "_")
    return df
