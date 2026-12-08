import os
import sys
import logging
import time
import threading
from copy import deepcopy
from datetime import datetime, timezone

import httpx
from dotenv import load_dotenv
from sqlalchemy import text

# Ensure configuration boundaries map accurately
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logger = logging.getLogger(__name__)

# Load .env from config directory with robust path resolution
dotenv_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config', '.env')
load_dotenv(dotenv_path)

CACHE_TTL_SECONDS = int(os.getenv("CLIMATE_CACHE_TTL_SECONDS", "1200"))
MAX_429_RETRIES = int(os.getenv("CLIMATE_429_RETRIES", "2"))
_CACHE_LOCK = threading.Lock()
# Coordinate-keyed process cache: (monotonic fetch time, Open-Meteo payload).
_CLIMATE_CACHE = {}

# Storage pipeline (wired lazily in __main__ to avoid a hard import-time
# dependency and keep the ingestion services importable in any context).
try:
    from core.processor import AthGadDataProcessor
except ImportError:
    AthGadDataProcessor = None


class ClimateIngestionService:
    def __init__(self):
        self.base_url = "https://api.open-meteo.com/v1/forecast"
        self.lat = os.getenv("REGIONAL_LAT", "-1.2921")
        self.lon = os.getenv("REGIONAL_LONG", "37.9942")

    @property
    def _cache_key(self):
        return (str(self.lat).strip(), str(self.lon).strip())

    @staticmethod
    def _retry_delay(response, attempt):
        """Honor a short Retry-After when supplied, otherwise exponential backoff."""
        try:
            retry_after = float(response.headers.get("Retry-After", ""))
            if retry_after >= 0:
                return min(retry_after, 2.0)
        except (TypeError, ValueError, AttributeError):
            pass
        return 0.25 * (2 ** attempt)

    def _stored_climate_fallback(self) -> dict:
        """Return recent stored Neon climate rows in Open-Meteo payload shape."""
        try:
            from core.db_helper import get_db_engine

            with get_db_engine().connect() as connection:
                rows = connection.execute(text("""
                    SELECT timestamp, temperature_max, temperature_min,
                           precipitation_sum, evapotranspiration
                    FROM climate_records
                    WHERE timestamp >= NOW() - INTERVAL '45 days'
                    ORDER BY timestamp ASC
                """)).fetchall()
            if not rows:
                return {}
            daily = {
                "time": [],
                "temperature_2m_max": [],
                "temperature_2m_min": [],
                "precipitation_sum": [],
                "et0_fao_evapotranspiration": [],
            }
            for row in rows:
                timestamp = row.timestamp
                if isinstance(timestamp, str):
                    timestamp = datetime.fromisoformat(timestamp)
                if timestamp.tzinfo is not None:
                    timestamp = timestamp.astimezone(timezone.utc).replace(tzinfo=None)
                daily["time"].append(timestamp.strftime("%Y-%m-%d"))
                daily["temperature_2m_max"].append(row.temperature_max)
                daily["temperature_2m_min"].append(row.temperature_min)
                daily["precipitation_sum"].append(row.precipitation_sum)
                daily["et0_fao_evapotranspiration"].append(row.evapotranspiration)
            return {"latitude": float(self.lat), "longitude": float(self.lon), "daily": daily}
        except Exception as e:
            logger.warning("Climate stored-data fallback unavailable: %s", e)
            return {}

    def _cached_payload(self, allow_stale=False):
        with _CACHE_LOCK:
            cached = _CLIMATE_CACHE.get(self._cache_key)
            if cached is None:
                return {}
            fetched_at, payload = cached
            if not allow_stale and time.monotonic() - fetched_at >= CACHE_TTL_SECONDS:
                return {}
            return deepcopy(payload)

    def fetch_daily_climate_metrics(self) -> dict:
        """Fetch climate data with a short TTL cache and a 429-safe fallback."""
        cached = self._cached_payload()
        if cached:
            logger.debug("Using cached climate payload for (%s, %s).", self.lat, self.lon)
            return cached

        params = {
            "latitude": self.lat,
            "longitude": self.lon,
            "daily": ["temperature_2m_max", "temperature_2m_min", "precipitation_sum", "et0_fao_evapotranspiration"],
            "timezone": "Africa/Nairobi",
            "past_days": 30,
            "forecast_days": 1,
        }
        was_rate_limited = False
        try:
            for attempt in range(MAX_429_RETRIES + 1):
                logger.info("Initiating Climate Ingestion request for Coordinates: (%s, %s)...", self.lat, self.lon)
                response = httpx.get(self.base_url, params=params, timeout=15.0)
                if response.status_code == 200:
                    payload = response.json()
                    if payload and payload.get("daily"):
                        with _CACHE_LOCK:
                            _CLIMATE_CACHE[self._cache_key] = (time.monotonic(), deepcopy(payload))
                        logger.info("Climate Ingestion Engine: Extraction successful.")
                        return payload
                    logger.warning("Climate API returned an empty daily payload.")
                    break
                if response.status_code == 429:
                    was_rate_limited = True
                    if attempt < MAX_429_RETRIES:
                        delay = self._retry_delay(response, attempt)
                        logger.warning("Climate API rate limited (429); retrying in %.2fs (%s/%s).", delay, attempt + 1, MAX_429_RETRIES)
                        time.sleep(delay)
                        continue
                    logger.warning("Climate API remains rate limited after %s retries.", MAX_429_RETRIES)
                    break
                logger.warning("Climate Ingestion Engine Warning: Received status code %s", response.status_code)
                break
        except httpx.ConnectTimeout:
            logger.error("Open-Meteo API timed out; using stored/cache fallback if available.")
        except Exception as e:
            logger.error("Unexpected Ingestion Error occurred: %s", e)

        if was_rate_limited:
            stored = self._stored_climate_fallback()
            if stored:
                return stored
        # Stale cache is useful during outages and rate limiting; never return a
        # fabricated empty payload if a previous successful fetch is available.
        return self._cached_payload(allow_stale=True)


if __name__ == "__main__":
    service = ClimateIngestionService()
    raw_data = service.fetch_daily_climate_metrics()
    print("Sample Ingested JSON Structure looks like:\n", list(raw_data.keys()))
    if raw_data and AthGadDataProcessor is not None:
        processor = AthGadDataProcessor()
        processor.process_and_store_climate(raw_data)
        print("Climate Ingestion Pipeline: data persisted to climate_records.")
    else:
        print("Climate Ingestion Pipeline: no data to store (or processor unavailable).")
