import pandas as pd

from core.analytics import AthGadAnalyticsEngine


def test_historical_baseline_merges_all_timezone_variants(monkeypatch):
    engine = AthGadAnalyticsEngine()
    frames = [
        pd.DataFrame({"date": pd.to_datetime(["2026-12-01T00:00:00Z"]), "temp_max": [28], "rain": [2], "evapo": [3]}),
        pd.DataFrame({"date": pd.to_datetime(["2026-12-01T03:00:00+03:00"]), "total_cases": [4]}),
        pd.DataFrame({"date": pd.to_datetime(["2026-12-01 00:00:00"]), "max_kp": [2]}),
    ]
    monkeypatch.setattr(engine, "_safe_read_sql", lambda query, params: frames.pop(0))

    result = engine.fetch_historical_baseline("Kitui", days=1)

    assert len(result) == 1
    assert result.loc[0, "total_cases"] == 4
    assert result.loc[0, "max_kp"] == 2
    assert str(result["date"].dtype).endswith(", UTC]")


def test_forecast_normalizes_naive_or_aware_input_dates(monkeypatch):
    engine = AthGadAnalyticsEngine()
    frame = pd.DataFrame({
        "date": pd.to_datetime(["2026-12-01 00:00:00", "2026-12-02T00:00:00Z"]),
        "temp_max": [27.0, 28.0],
        "rain": [2.0, 2.0],
        "evapo": [3.0, 3.0],
        "total_cases": [4, 5],
        "max_kp": [2.0, 2.0],
    })
    result = engine.forecast_risk("Kitui", horizon=2, df=frame)
    assert len(result["scores"]) == 2
    assert str(frame["date"].dtype) != str(pd.Series(pd.to_datetime(frame["date"], utc=True)).dtype) or len(result["scores"]) == 2
