"""Pandas helpers for consistent date-key handling."""

import pandas as pd


def normalize_date_col(df: pd.DataFrame, col: str = "date") -> pd.DataFrame:
    """Normalize a datetime column to UTC-naive values, preserving the input.

    Naive timestamps are interpreted as UTC. Invalid or missing values become
    ``NaT``. Using one representation for every DataFrame avoids merge errors
    between timezone-aware and timezone-naive datetime columns.
    """
    if df is None or df.empty or col not in df.columns:
        return df
    normalized = df.copy()
    timestamps = pd.to_datetime(normalized[col], utc=True, errors="coerce")
    normalized[col] = timestamps.dt.tz_localize(None)
    return normalized
