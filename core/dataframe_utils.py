"""Pandas helpers for consistent date-key handling."""

import pandas as pd


def align_merge_date(df: pd.DataFrame, col: str = "date") -> pd.DataFrame:
    """Return a copy whose date column is consistently UTC-aware.

    Naive timestamps are interpreted as UTC. Invalid or missing values become
    ``NaT``. Apply this helper to every DataFrame participating in a date-keyed
    merge, join, or reindex operation.
    """
    if df is None or df.empty or col not in df.columns:
        return df
    aligned = df.copy()
    aligned[col] = pd.to_datetime(aligned[col], utc=True, errors="coerce")
    return aligned


def normalize_date_col(df: pd.DataFrame, col: str = "date") -> pd.DataFrame:
    """Normalize a datetime column to UTC-naive values, preserving the input.

    Kept for callers that require naive timestamps. For joins, prefer
    :func:`align_merge_date` and use its UTC-aware representation on all sides.
    """
    aligned = align_merge_date(df, col)
    if aligned is None or aligned.empty or col not in aligned.columns:
        return aligned
    aligned[col] = aligned[col].dt.tz_localize(None)
    return aligned
