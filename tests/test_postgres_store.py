"""Postgres store tests, run against a real server.

Set DEVELOPER_INTELLIGENCE_TEST_DATABASE_URL to a throwaway database
before running, for example:

    DEVELOPER_INTELLIGENCE_TEST_DATABASE_URL=postgresql://devintel:devintel@127.0.0.1:5432/devintel_test pytest tests/test_postgres_store.py

The fixture drops and recreates the events table in that database, so
never point it at a database with data you want to keep. Without the
variable, or without psycopg installed, these tests skip.
"""

import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from sample_events import EVENTS  # noqa: E402

import developer_intelligence.main as main_module  # noqa: E402

try:
    import psycopg  # noqa: F401
except ImportError:
    psycopg = None

from developer_intelligence.postgres_store import PostgresStore  # noqa: E402

TEST_DSN = os.environ.get("DEVELOPER_INTELLIGENCE_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DSN or psycopg is None,
    reason="needs DEVELOPER_INTELLIGENCE_TEST_DATABASE_URL and psycopg",
)


@pytest.fixture()
def store():
    store = PostgresStore(TEST_DSN)
    with store.conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS events")
    store = PostgresStore(TEST_DSN)
    yield store
    with store.conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS events")


@pytest.fixture()
def client(store):
    main_module.store = store
    return TestClient(main_module.app)


def post_event(client, event_type, payload):
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "X-GitHub-Event": event_type}
    return client.post("/webhooks/github", content=body, headers=headers)


def seed(client):
    for event_type, payload in EVENTS:
        response = post_event(client, event_type, payload)
        assert response.status_code == 200


def event(service="svc", event_type="push", created_at="2026-11-10T10:00:00Z",
          ref="main", status=None):
    return {
        "service": service,
        "repository": f"org/{service}",
        "event_type": event_type,
        "actor": "dev",
        "summary": "synthetic",
        "ref": ref,
        "environment": "production" if event_type == "deployment" else None,
        "status": status,
        "created_at": created_at,
    }


def test_add_and_list_round_trip(store):
    event_id = store.add_event(event())
    assert isinstance(event_id, int)
    rows = store.list_events()
    assert len(rows) == 1
    assert rows[0]["id"] == event_id
    assert rows[0]["service"] == "svc"
    assert rows[0]["summary"] == "synthetic"
    assert rows[0]["received_at"]


def test_list_events_filters(store):
    store.add_event(event(service="a", event_type="push"))
    store.add_event(event(service="a", event_type="deployment", status="success"))
    store.add_event(event(service="b", event_type="push"))
    assert len(store.list_events(service="a")) == 2
    assert len(store.list_events(event_type="push")) == 2
    assert len(store.list_events(service="b", event_type="push")) == 1
    assert store.list_events(service="missing") == []


def test_empty_store(store):
    assert store.list_events() == []
    assert store.list_services() == []
    assert store.service_metrics("svc") is None
    assert store.get_service("svc") is None


def test_list_services_counts_and_last_deployment(store):
    store.add_event(event(service="checkout-api", event_type="push",
                          created_at="2026-11-10T15:42:00Z"))
    store.add_event(event(service="checkout-api", event_type="deployment",
                          created_at="2026-11-10T16:20:00Z", status="success"))
    store.add_event(event(service="checkout-api", event_type="deployment",
                          created_at="2026-11-10T17:00:00Z", status="failure"))
    services = store.list_services()
    assert len(services) == 1
    service = services[0]
    assert service["event_count"] == 3
    assert service["push_count"] == 1
    assert service["deployment_count"] == 2
    assert service["last_deployment_environment"] == "production"
    assert service["last_deployment_status"] == "failure"


def test_seeded_services_and_metrics_match_sqlite(client):
    seed(client)
    response = client.get("/services")
    assert response.status_code == 200
    by_name = {row["service"]: row for row in response.json()}
    assert by_name["checkout-api"]["event_count"] == 5
    assert by_name["checkout-api"]["push_count"] == 2
    assert by_name["checkout-api"]["deployment_count"] == 2
    assert by_name["checkout-api"]["last_deployment_status"] == "success"
    assert by_name["checkout-api"]["metrics"]["deployment_frequency_per_day"] == 0.29
    assert by_name["checkout-api"]["metrics"]["median_lead_time_seconds"] == 2280
    assert by_name["storefront-web"]["event_count"] == 4
    assert by_name["storefront-web"]["metrics"]["deployment_frequency_per_day"] == 0.14
    assert by_name["storefront-web"]["metrics"]["median_lead_time_seconds"] == 74340
    assert by_name["billing-worker"]["event_count"] == 4
    assert by_name["billing-worker"]["metrics"]["deployment_frequency_per_day"] == 0.0
    assert by_name["billing-worker"]["metrics"]["median_lead_time_seconds"] is None
    assert by_name["billing-worker"]["last_deployment_status"] == "failure"


def test_service_detail_and_metrics_endpoint(client):
    seed(client)
    response = client.get("/services/checkout-api")
    assert response.status_code == 200
    assert len(response.json()["recent_events"]) == 5
    assert client.get("/services/missing").status_code == 404
    response = client.get("/services/checkout-api/metrics")
    assert response.status_code == 200
    assert response.json()["deployments_in_window"] == 2
    assert client.get("/services/missing/metrics").status_code == 404
