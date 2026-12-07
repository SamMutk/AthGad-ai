import json
from datetime import datetime

from core.county_registry import COVERED_COUNTIES
from services import health_ingestion, ingestion_runner


class _Response:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


def test_ministry_normalizer_preserves_zero_counts_and_rates():
    row = health_ingestion.MinistryHealthProvider()._normalize_row({
        "county": "Kitui",
        "disease": "Malaria",
        "reported_cases": 0,
        "cases": 12,
        "facility_reporting_rate_pct": 0,
        "reporting_rate": 88,
    })

    assert row["reported_cases"] == 0
    assert row["facility_reporting_rate_pct"] == 0.0


def test_ministry_api_accepts_alternate_county_fields(monkeypatch):
    provider = health_ingestion.MinistryHealthProvider()
    provider.api_url = "https://health.example.test"
    monkeypatch.setattr(
        health_ingestion.httpx,
        "get",
        lambda *args, **kwargs: _Response([
            {
                "county_name": "Kitui",
                "disease": "Malaria",
                "date": "2026-12-01",
                "cases": 3,
            },
            {
                "sub_county": "Makueni",
                "disease": "Cholera",
                "date": "2026-12-01",
                "cases": 1,
            },
        ]),
    )

    rows = provider._fetch_from_api()

    assert [row["county"] for row in rows] == ["Kitui", "Makueni"]


def test_nphl_provider_reads_official_metrics_and_normalizes_counties(monkeypatch):
    provider = health_ingestion.NphlHealthProvider()
    payload = {
        "geography": {
            "byCounty": [
                {"county": "Marsabit", "totalCases": 2},
                {"county": "MARSABIT", "totalCases": 1},
                {"county": "Kitui", "totalCases": 0},
                {"county": "Nairobi", "totalCases": 25},
            ]
        }
    }
    requested = []

    def fake_get(url, **kwargs):
        requested.append(url)
        return _Response(payload)

    monkeypatch.setattr(health_ingestion.httpx, "get", fake_get)

    rows = provider.fetch_weekly_payload()

    assert requested == ["https://dl.nphl.go.ke/api/analytics/metrics"]
    assert [row["county"] for row in rows] == ["Kitui", "Marsabit"]
    assert [row["reported_cases"] for row in rows] == [0, 3]
    assert all(row["disease_type"] == "Ebola" for row in rows)
    assert all(row["source"] == "nphl" for row in rows)
    assert datetime.strptime(rows[0]["timestamp"], "%Y-%m-%d %H:%M:%S")


def test_nphl_provider_is_selectable_from_environment(monkeypatch):
    monkeypatch.setenv("HEALTH_DATA_SOURCE", "nphl")

    assert isinstance(health_ingestion.get_health_provider(), health_ingestion.NphlHealthProvider)


class _DatabaseConnection:
    def __init__(self):
        self.statements = []

    def execute(self, statement, params):
        self.statements.append((str(statement), params))


class _Transaction:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class _DatabaseEngine:
    def __init__(self):
        self.connection = _DatabaseConnection()

    def begin(self):
        return _Transaction(self.connection)


class _Processor:
    def __init__(self):
        self.payload = None

    def process_and_store_health(self, payload):
        self.payload = payload


def test_nphl_snapshots_replace_old_ebola_rows(monkeypatch):
    engine = _DatabaseEngine()
    processor = _Processor()
    monkeypatch.setattr(ingestion_runner, "get_db_engine", lambda: engine)
    payload = json.dumps([{
        "timestamp": "2026-12-07 10:00:00",
        "county": "Marsabit",
        "disease_type": "Ebola",
        "reported_cases": 3,
        "source": "nphl",
    }])

    stored = ingestion_runner._store_health_payload(processor, payload)

    assert stored == 1
    delete_sql, params = engine.connection.statements[0]
    assert "WHERE disease_type = 'Ebola'" in delete_sql
    assert set(params.values()) == set(COVERED_COUNTIES)
    assert processor.payload == payload
