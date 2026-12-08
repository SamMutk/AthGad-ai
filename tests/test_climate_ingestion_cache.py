import time
from types import SimpleNamespace

from services import climate_ingestion
from services.climate_ingestion import ClimateIngestionService


class _Response:
    def __init__(self, status_code, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.headers = headers or {}

    def json(self):
        return self._payload


def _payload(day="2026-12-01"):
    return {"daily": {"time": [day], "temperature_2m_max": [30]}}


def test_climate_fetch_caches_success_for_ttl(monkeypatch):
    climate_ingestion._CLIMATE_CACHE.clear()
    calls = []
    monkeypatch.setattr(climate_ingestion.httpx, "get", lambda *a, **k: calls.append(1) or _Response(200, _payload()))
    service = ClimateIngestionService()

    first = service.fetch_daily_climate_metrics()
    second = service.fetch_daily_climate_metrics()

    assert first == second
    assert len(calls) == 1


def test_climate_fetch_retries_429_then_succeeds(monkeypatch):
    climate_ingestion._CLIMATE_CACHE.clear()
    responses = iter([_Response(429), _Response(200, _payload())])
    calls = []
    monkeypatch.setattr(climate_ingestion.httpx, "get", lambda *a, **k: calls.append(1) or next(responses))
    monkeypatch.setattr(climate_ingestion.time, "sleep", lambda seconds: None)

    result = ClimateIngestionService().fetch_daily_climate_metrics()

    assert result == _payload()
    assert len(calls) == 2


def test_climate_429_falls_back_to_neon_rows(monkeypatch):
    climate_ingestion._CLIMATE_CACHE.clear()
    monkeypatch.setattr(climate_ingestion, "MAX_429_RETRIES", 0)
    monkeypatch.setattr(climate_ingestion.httpx, "get", lambda *a, **k: _Response(429))
    monkeypatch.setattr(climate_ingestion.time, "sleep", lambda seconds: None)
    service = ClimateIngestionService()
    fallback = _payload("2026-11-30")
    monkeypatch.setattr(service, "_stored_climate_fallback", lambda: fallback)

    assert service.fetch_daily_climate_metrics() == fallback


def test_stale_cache_is_used_when_rate_limited_and_storage_unavailable(monkeypatch):
    climate_ingestion._CLIMATE_CACHE.clear()
    monkeypatch.setattr(climate_ingestion, "MAX_429_RETRIES", 0)
    monkeypatch.setattr(climate_ingestion.httpx, "get", lambda *a, **k: _Response(429))
    monkeypatch.setattr(climate_ingestion.time, "sleep", lambda seconds: None)
    service = ClimateIngestionService()
    old = _payload("2026-11-29")
    climate_ingestion._CLIMATE_CACHE[service._cache_key] = (time.monotonic() - 9999, old)
    monkeypatch.setattr(service, "_stored_climate_fallback", lambda: {})

    assert service.fetch_daily_climate_metrics() == old
