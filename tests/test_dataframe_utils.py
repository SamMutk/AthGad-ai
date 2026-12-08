import pandas as pd

from core.dataframe_utils import align_merge_date


def test_align_merge_date_converts_aware_and_naive_values_to_utc_aware():
    frame = pd.DataFrame({
        "date": ["2026-12-01T12:00:00+03:00", "2026-12-02 09:00:00", "bad-date"]
    })
    aligned = align_merge_date(frame)
    assert str(aligned["date"].dtype).endswith(", UTC]")
    assert aligned["date"].iloc[0] == pd.Timestamp("2026-12-01 09:00:00", tz="UTC")
    assert aligned["date"].iloc[1] == pd.Timestamp("2026-12-02 09:00:00", tz="UTC")
    assert pd.isna(aligned["date"].iloc[2])
    assert frame["date"].iloc[0] == "2026-12-01T12:00:00+03:00"


def test_align_merge_date_is_safe_for_merge_with_mixed_timezones():
    left = align_merge_date(pd.DataFrame({"date": pd.to_datetime(["2026-12-01T00:00:00Z"])}))
    right = align_merge_date(pd.DataFrame({"date": pd.to_datetime(["2026-12-01 03:00:00+03:00"])}))
    merged = left.merge(right, on="date")
    assert len(merged) == 1


def test_align_merge_date_returns_none_or_empty_unchanged():
    assert align_merge_date(None) is None
    frame = pd.DataFrame()
    assert align_merge_date(frame) is frame
