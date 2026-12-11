import hashlib
import os
import sys
import logging
import pandas as pd
import numpy as np
from zoneinfo import ZoneInfo
EAT_TZ = ZoneInfo("Africa/Nairobi")
from datetime import datetime
from sklearn.ensemble import IsolationForest
from core.db_helper import get_db_engine
from sqlalchemy import text
from core.id_codes import new_alert_code
from core.county_registry import (
    build_dynamic_threat_report,
    proactive_actions_for_risk,
)
from core.dataframe_utils import align_merge_date

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Deterministic per-county seasonal baselines (fallback when DB has no rows)
# ---------------------------------------------------------------------------

COUNTY_BASELINES = {
    "Kitui":         (30.0, 4.0, 4.0, 12, 2.0),
    "Machakos":      (28.5, 6.0, 3.4, 18, 2.0),
    "Makueni":       (29.5, 5.0, 3.8, 14, 2.0),
    "Marsabit":      (26.0, 2.0, 4.5,  8, 2.0),
    "Isiolo":        (29.0, 3.0, 4.2, 10, 2.0),
    "Meru":          (24.0, 9.0, 3.0, 22, 2.0),
    "Embu":          (25.0, 8.0, 3.2, 20, 2.0),
    "Tharaka-Nithi": (26.0, 7.0, 3.3, 16, 2.0),
}

DEFAULT_CONTAMINATION = 0.15
COUNTY_CONTAMINATION = {
    "Kitui": 0.15,
    "Machakos": 0.12,
    "Makueni": 0.15,
    "Marsabit": 0.20,
    "Isiolo": 0.18,
    "Meru": 0.10,
    "Embu": 0.10,
    "Tharaka-Nithi": 0.12,
}

_schema_verified = False


def ensure_risk_alerts_schema():
    """Safely adds threat_summary and main_causes columns if missing."""
    global _schema_verified
    if _schema_verified:
        return
    try:
        with get_db_engine().begin() as conn:
            conn.execute(text("""
                ALTER TABLE risk_alerts
                ADD COLUMN IF NOT EXISTS threat_summary TEXT,
                ADD COLUMN IF NOT EXISTS main_causes TEXT;
            """))
        _schema_verified = True
    except Exception as e:
        logger.warning("Schema check warning on risk_alerts: %s", e)


def _load_contamination_overrides():
    """Loads optional per-county contamination overrides from env (JSON)."""
    raw = os.getenv("CONTAMINATION_OVERRIDES", "").strip()
    if not raw:
        return {}
    try:
        import json
        return json.loads(raw)
    except Exception:
        return {}


class AthGadAnalyticsEngine:
    def __init__(self):
        self.w_climate = 0.40
        self.w_health = 0.40
        self.w_space = 0.20
        self._contamination_overrides = _load_contamination_overrides()

    def _baseline_frame(self, county: str, days: int) -> pd.DataFrame:
        """Builds a deterministic baseline DataFrame (no randomness)."""
        temp_max, rain, evapo, cases, kp = COUNTY_BASELINES.get(
            county, (28.0, 5.0, 3.5, 12, 2.0)
        )
        dates = pd.date_range(end=datetime.now(), periods=days, freq="D").normalize()
        return pd.DataFrame({
            "date": dates,
            "temp_max": np.full(days, temp_max),
            "rain": np.full(days, rain),
            "evapo": np.full(days, evapo),
            "total_cases": np.full(days, cases),
            "max_kp": np.full(days, kp),
        })

    def _safe_read_sql(self, query: str, params: dict) -> pd.DataFrame:
        """Read SQL resiliently; return empty data on database errors."""
        try:
            engine = get_db_engine()
            return pd.read_sql_query(text(query), engine, params=params)
        except Exception as e:
            logger.warning("Analytics read warning (query): %s", e)
            return pd.DataFrame()

    def fetch_historical_baseline(self, county: str, days=30) -> pd.DataFrame:
        """Read and merge county climate, health, and space-weather histories."""
        climate_query = """
            SELECT date_trunc('day', timestamp) as date,
                   AVG(temperature_max) as temp_max,
                   AVG(precipitation_sum) as rain,
                   AVG(evapotranspiration) as evapo
            FROM climate_records
            WHERE timestamp >= NOW() - INTERVAL '1 day' * :days
            GROUP BY date ORDER BY date;
        """
        health_query = """
            SELECT date_trunc('day', timestamp) as date,
                   SUM(reported_cases) as total_cases
            FROM health_records
            WHERE timestamp >= NOW() - INTERVAL '1 day' * :days
              AND county = :county
            GROUP BY date ORDER BY date;
        """
        space_query = """
            SELECT date_trunc('day', timestamp) as date,
                   MAX(kp_index) as max_kp
            FROM space_weather_records
            WHERE timestamp >= NOW() - INTERVAL '1 day' * :days
            GROUP BY date ORDER BY date;
        """
        df_climate = self._safe_read_sql(climate_query, {"days": days})
        df_health = self._safe_read_sql(health_query, {"days": days, "county": county})
        df_space = self._safe_read_sql(space_query, {"days": days})

        if df_climate.empty:
            df_climate = self._baseline_frame(county, days)[["date", "temp_max", "rain", "evapo"]]
        if df_health.empty:
            df_health = self._baseline_frame(county, days)[["date", "total_cases"]]
        if df_space.empty:
            df_space = self._baseline_frame(county, days)[["date", "max_kp"]]

        df_climate = align_merge_date(df_climate, "date")
        df_health = align_merge_date(df_health, "date")
        df_space = align_merge_date(df_space, "date")
        master_df = pd.merge(df_climate, df_health, on="date", how="outer")
        master_df = align_merge_date(master_df, "date")
        master_df = pd.merge(master_df, df_space, on="date", how="outer")
        master_df = master_df.sort_values("date").reset_index(drop=True)
        return master_df.bfill().ffill().fillna(0)

    def compute_anomaly_scores(self, df: pd.DataFrame, county: str = "Kitui") -> np.ndarray:
        """Return calibrated anomaly scores without sub-storm Kp noise amplification."""
        features = ["temp_max", "rain", "evapo", "total_cases", "max_kp"]
        if df is None or df.empty or len(df) < 2:
            return np.zeros(len(df) if df is not None and not df.empty else 1)

        work_df = df[features].copy()
        # Clamp quiet geomagnetic activity (Kp < 4.5) to baseline 2.0 so routine solar wind
        # variation does not dominate IsolationForest tree splits
        work_df["max_kp"] = np.where(work_df["max_kp"] < 4.5, 2.0, work_df["max_kp"])

        X = work_df.values
        if np.all(np.std(X, axis=0) < 1e-6):
            return np.zeros(len(X))

        contamination = self._contamination_overrides.get(
            county, COUNTY_CONTAMINATION.get(county, DEFAULT_CONTAMINATION)
        )
        iso_forest = IsolationForest(contamination=contamination, random_state=42)
        iso_forest.fit(X)
        raw_scores = iso_forest.decision_function(X)
        # Floor denominator to prevent min-max stretching on low-variance windows
        denom = max(float(raw_scores.max() - raw_scores.min()), 0.15)
        scores = (raw_scores.max() - raw_scores) / denom
        return np.clip(scores, 0.0, 1.0)

    def explain_anomaly_drivers(self, df: pd.DataFrame) -> dict:
        """
        Extracts signed Z-scores and percentage shifts for the latest observation
        against the 30-day rolling window, respecting NOAA Kp >= 5.0 storm thresholds.
        """
        features = ["temp_max", "rain", "evapo", "total_cases", "max_kp"]
        if df is None or len(df) < 2:
            return {"dominant_feature": "none", "direction": "stable", "drivers": {}}

        latest = df.iloc[-1]
        history = df.iloc[:-1]
        drivers = {}

        for col in features:
            series = pd.to_numeric(history[col], errors="coerce").dropna()
            val = float(pd.to_numeric(latest[col], errors="coerce") or 0.0)
            if len(series) == 0:
                mean, std = val, 0.0
            else:
                mean = float(series.mean())
                std = float(series.std())

            effective_std = max(std, abs(mean) * 0.12, 0.5)
            z_score = (val - mean) / effective_std
            pct_change = ((val - mean) / (abs(mean) + 1e-6)) * 100.0 if abs(mean) > 1e-6 else 0.0

            # Suppress sub-storm Kp Z-scores below NOAA G1 (Kp 5.0)
            if col == "max_kp" and val < 5.0:
                z_score = 0.0

            drivers[col] = {
                "current": round(val, 2),
                "baseline_avg": round(mean, 2),
                "z_score": round(z_score, 2),
                "pct_change": round(pct_change, 1),
            }

        dominant_col = max(drivers, key=lambda k: abs(drivers[k]["z_score"]))
        dominant_z = drivers[dominant_col]["z_score"]
        if dominant_z >= 0.75:
            direction = "spike"
        elif dominant_z <= -0.75:
            direction = "drop"
        else:
            direction = "stable"

        return {
            "dominant_feature": dominant_col,
            "direction": direction,
            "drivers": drivers,
        }

    def explain_anomaly_drivers(self, df: pd.DataFrame) -> dict:
        """
        Extracts signed Z-scores and percentage shifts for the latest observation
        against the 30-day rolling window so threat descriptions reflect live data.
        """
        features = ["temp_max", "rain", "evapo", "total_cases", "max_kp"]
        if df is None or len(df) < 2:
            return {"dominant_feature": "none", "direction": "stable", "drivers": {}}

        latest = df.iloc[-1]
        history = df.iloc[:-1]
        drivers = {}

        for col in features:
            series = pd.to_numeric(history[col], errors="coerce").dropna()
            val = float(pd.to_numeric(latest[col], errors="coerce") or 0.0)
            if len(series) == 0:
                mean, std = val, 0.0
            else:
                mean = float(series.mean())
                std = float(series.std())

            # Compare against rolling std (with a sensible minimum floor to avoid noise spikes)
            effective_std = max(std, abs(mean) * 0.10, 0.25)
            z_score = (val - mean) / effective_std
            pct_change = ((val - mean) / (abs(mean) + 1e-6)) * 100.0 if abs(mean) > 1e-6 else 0.0

            drivers[col] = {
                "current": round(val, 2),
                "baseline_avg": round(mean, 2),
                "z_score": round(z_score, 2),
                "pct_change": round(pct_change, 1),
            }

        dominant_col = max(drivers, key=lambda k: abs(drivers[k]["z_score"]))
        dominant_z = drivers[dominant_col]["z_score"]
        if dominant_z >= 0.75:
            direction = "spike"
        elif dominant_z <= -0.75:
            direction = "drop"
        else:
            direction = "stable"

        return {
            "dominant_feature": dominant_col,
            "direction": direction,
            "drivers": drivers,
        }

    def _compute_adaptive_weights(self, df: pd.DataFrame) -> dict:
        """Dynamically adjust domain weights based on recent volatility."""
        defaults = {"climate": self.w_climate, "health": self.w_health, "space": self.w_space}
        if df is None or df.empty or len(df) < 3:
            return defaults

        def _volatility(series, ref_scale):
            s = pd.to_numeric(series, errors="coerce").dropna()
            if len(s) < 2 or ref_scale <= 0:
                return 0.0
            mean = float(s.mean())
            if mean <= 0:
                return 0.0
            return min(float(s.std() / mean) / ref_scale, 1.0)

        vol_climate = _volatility(df.get("temp_max"), 0.5) + _volatility(df.get("rain"), 1.0)
        vol_health = _volatility(df.get("total_cases"), 1.0)
        vol_space = _volatility(df.get("max_kp"), 1.0)
        raw = {
            "climate": max(defaults["climate"] + vol_climate * 0.15, 0.05),
            "health": max(defaults["health"] + vol_health * 0.15, 0.05),
            "space": max(defaults["space"] + vol_space * 0.15, 0.05),
        }
        total = sum(raw.values())
        return {k: round(v / total, 4) for k, v in raw.items()}

    def _day_modulation(self, county: str, base_date, day_index: int) -> float:
        """Deterministic per-county daily offset (range ±5%)."""
        seed_src = f"{county}|{base_date}|{day_index}"
        digest = hashlib.sha1(seed_src.encode("utf-8")).digest()
        num = int.from_bytes(digest[:4], "little") / float(2**32)
        return (num - 0.5) * 0.10

    def forecast_risk(self, county: str = "Kitui", horizon: int = 7,
                      start_offset: int = 1, df: pd.DataFrame = None,
                      explanation: dict = None) -> dict:
        """Forecast future risk, normalizing date keys before any alignment."""
        if df is None:
            df = self.fetch_historical_baseline(county=county, days=30)
        if df is None or df.empty:
            return {"scores": [], "trend": "stable", "method": "exponential-smoothing"}
        df = align_merge_date(df, "date")
        if explanation is None:
            explanation = self.explain_anomaly_drivers(df)

        weights = self._compute_adaptive_weights(df)
        features = {
            "climate": ("temp_max", 20.0, 42.0),
            "health": ("total_cases", 0.0, 100.0),
            "space": ("max_kp", 0.0, 9.0),
        }

        def _normalize_series(col, lo, hi):
            s = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
            return (s - lo) / (hi - lo) if hi > lo else s * 0.0

        norm = {
            domain: _normalize_series(col, lo, hi).clip(0.0, 1.0).values
            for domain, (col, lo, hi) in features.items()
        }
        base_score = sum(weights[domain] * float(np.mean(norm[domain])) for domain in features)
        base_date = datetime.now().date()
        forecasts = []
        for i in range(horizon):
            day_num = start_offset + i
            modulation = self._day_modulation(county, base_date, day_num)
            day_scores = []
            for domain in features:
                series = norm[domain]
                if len(series) >= 2:
                    idx = np.arange(len(series), dtype=float)
                    slope = np.polyfit(idx, series, 1)[0]
                    alpha = 0.3
                    level = float(series[-1])
                    for value in series:
                        level = alpha * value + (1 - alpha) * level
                    projected = min(max(level + slope * day_num + modulation, 0.0), 1.0)
                else:
                    projected = float(series[-1]) if len(series) else 0.0
                day_scores.append(weights[domain] * projected)
            forecasts.append(round(min(sum(day_scores), 1.0), 4))

        used = set()
        for j, value in enumerate(forecasts):
            probe, guard = value, 0
            while probe in used and guard < 1000:
                probe = round(min(probe + 0.005, 1.0), 4)
                if probe == 1.0 and 1.0 in used:
                    probe = round(max(value - 0.005 * (j + 1), 0.0), 4)
                guard += 1
            forecasts[j] = probe
            used.add(probe)

        if len(forecasts) >= 2:
            if forecasts[-1] > forecasts[0] + 0.02:
                trend = "rising"
            elif forecasts[-1] < forecasts[0] - 0.02:
                trend = "falling"
            else:
                trend = "stable"
        else:
            trend = "stable"

        final_score = forecasts[-1] if forecasts else base_score
        predicted_level = "Low" if final_score < 0.35 else "Medium" if final_score < 0.70 else "High"
        return {
            "horizon_days": horizon,
            "start_offset": start_offset,
            "scores": forecasts,
            "trend": trend,
            "method": "exponential-smoothing+linear-trend+modulation",
            "baseline_score": round(base_score, 3),
            "predicted_risk_level": predicted_level,
            "proactive_actions": proactive_actions_for_risk(county, predicted_level, explanation=explanation),
        }

    def calculate_composite_risk(self, county: str = "Kitui") -> dict:
        """Combine climate, health, and space data into a county risk score and dynamic threat report."""
        df = self.fetch_historical_baseline(county=county, days=30)
        df = align_merge_date(df, "date")
        anomaly_array = self.compute_anomaly_scores(df, county=county)
        latest_anomaly_severity = anomaly_array[-1] if len(anomaly_array) > 0 else 0.1
        explanation = self.explain_anomaly_drivers(df)

        current_temp = df["temp_max"].iloc[-1] if not df.empty else 30.0
        current_cases = df["total_cases"].iloc[-1] if not df.empty else 5
        current_kp = df["max_kp"].iloc[-1] if not df.empty else 1.0
        s_climate = min(max((current_temp - 20) / (42 - 20), 0.0), 1.0)
        s_health = min(max(current_cases / 100.0, 0.0), 1.0)
        s_space = min(max(current_kp / 9.0, 0.0), 1.0)
        weights = self._compute_adaptive_weights(df)
        base_fusion_score = (
            weights["climate"] * s_climate
            + weights["health"] * s_health
            + weights["space"] * s_space
        )
        final_composite_score = min(base_fusion_score + 0.15 * latest_anomaly_severity, 1.0)
        risk_level = "Low" if final_composite_score < 0.35 else "Medium" if final_composite_score < 0.70 else "High"

        threat_report = build_dynamic_threat_report(county, risk_level, explanation)

        try:
            forecast = self.forecast_risk(county=county, horizon=7, df=df, explanation=explanation)
        except Exception as e:
            logger.warning("Forecast warning (%s): %s", county, e)
            forecast = {"horizon_days": 7, "scores": [], "trend": "stable", "method": "exponential-smoothing"}

        result_payload = {
            "timestamp": datetime.now(EAT_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "composite_risk_score": float(round(final_composite_score, 3)),
            "risk_level": risk_level,
            "calamity_type": threat_report["primary_calamity"],
            "short_threat": threat_report["short_threat"],
            "threat_category": threat_report["threat_category"],
            "main_causes": threat_report["main_causes"],
            "advisory": threat_report,
            "metrics": {
                "climate_severity": float(round(s_climate, 2)),
                "health_severity": float(round(s_health, 2)),
                "space_weather_severity": float(round(s_space, 2)),
                "hidden_anomaly_factor": float(round(latest_anomaly_severity, 2)),
                "adaptive_weights": weights,
                "anomaly_explanation": explanation,
            },
            "forecast": forecast,
        }
        self._log_alert_to_db(
            risk_level,
            float(round(final_composite_score, 3)),
            county,
            threat_summary=threat_report["primary_calamity"],
            main_causes=threat_report["main_causes"],
        )
        return result_payload

    def _log_alert_to_db(self, level, score, county, threat_summary=None, main_causes=None):
        """Persist the risk row including generated threat description."""
        ensure_risk_alerts_schema()
        try:
            with get_db_engine().begin() as connection:
                connection.execute(text("""
                    INSERT INTO risk_alerts (
                        alert_code, timestamp, county, calculated_score,
                        risk_level, notified, threat_summary, main_causes
                    )
                    VALUES (
                        :alert_code, NOW(), :county, :score,
                        :level, FALSE, :threat_summary, :main_causes
                    );
                """), {
                    "alert_code": new_alert_code(county),
                    "score": score,
                    "level": level,
                    "county": county,
                    "threat_summary": threat_summary,
                    "main_causes": main_causes,
                })
                logger.info("Database Alert Sync: Record saved for %s (%s).", county, threat_summary)
                if level in ["Medium", "High"]:
                    connection.execute(text("""
                        UPDATE risk_alerts
                        SET notified = TRUE
                        WHERE county = :county AND risk_level = :level AND timestamp >= NOW() - (INTERVAL '1 minute');
                    """), {"county": county, "level": level})
            _maybe_prune_risk_alerts(keep_days=30)
        except Exception as e:
            logger.error("Database Logging Error: %s", e)


if __name__ == "__main__":
    engine = AthGadAnalyticsEngine()
    analysis_output = engine.calculate_composite_risk("Makueni")
    print("\nCleaned AI Core Execution Output Payload:\n", analysis_output)


_prune_insert_count = 0


def _maybe_prune_risk_alerts(keep_days: int = 30, every: int = 20):
    """Prune old risk rows periodically to bound table growth."""
    global _prune_insert_count
    _prune_insert_count += 1
    if _prune_insert_count % every != 0:
        return
    try:
        with get_db_engine().begin() as conn:
            conn.execute(text("""
                DELETE FROM risk_alerts
                WHERE timestamp < NOW() - make_interval(days => :days)
            """), {"days": keep_days})
    except Exception as e:
        logger.warning("Risk alert prune warning: %s", e)
