import pandas as pd

from core.dataframe_utils import normalize_date_col


def test_normalize_date_col_converts_aware_and_naive_values_to_utc_naive():
    frame = pd.DataFrame({
        "date": ["2026-12-01T12:00:00+03:00", "2026-12-02 09:00:00", "bad-date"]
    })
    normalized = normalize_date_col(frame)
    assert normalized["date"].dtype == "datetime64[ns]"
    assert normalized["date"].iloc[0] == pd.Timestamp("2026-12-01 09:00:00")
    assert normalized["date"].iloc[1] == pd.Timestamp("2026-12-02 09:00:00")
    assert pd.isna(normalized["date"].iloc[2])
    assert frame["date"].iloc[0] == "2026-12-01T12:00:00+03:00"


def test_normalize_date_col_is_safe_for_merge_with_mixed_timezones():
    left = normalize_date_col(pd.DataFrame({"date": pd.to_datetime(["2026-12-01T00:00:00Z"])}))
    right = normalize_date_col(pd.DataFrame({"date": pd.to_datetime(["2026-12-01 03:00:00+03:00"])}))
    merged = left.merge(right, on="date")
    assert len(merged) == 1


def test_normalize_date_col_returns_none_or_empty_unchanged():
    assert normalize_date_col(None) is None
    frame = pd.DataFrame()
    assert normalize_date_col(frame) is frame
