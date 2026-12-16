import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from sample_events import EVENTS  # noqa: E402

import developer_intelligence.main as main_module  # noqa: E402
from developer_intelligence.dashboard import render_dashboard  # noqa: E402
from developer_intelligence.store import Store  # noqa: E402


@pytest.fixture()
def client():
    main_module.store = Store(":memory:")
    return TestClient(main_module.app)


def post_event(client, event_type, payload):
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "X-GitHub-Event": event_type}
    return client.post("/webhooks/github", content=body, headers=headers)


def test_dashboard_empty_store(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "No events stored yet" in response.text
    assert "<table>" not in response.text


def test_dashboard_shows_seeded_services(client):
    for event_type, payload in EVENTS:
        post_event(client, event_type, payload)
    response = client.get("/")
    assert response.status_code == 200
    for name in ("checkout-api", "storefront-web", "billing-worker"):
        assert name in response.text
    assert "billing-worker to production finished with status failure" in response.text
    assert "status-failure" in response.text


def test_dashboard_shows_counts(client):
    for event_type, payload in EVENTS:
        post_event(client, event_type, payload)
    response = client.get("/")
    assert "<td>5</td>" in response.text  # checkout-api event count
    assert "<td>2</td>" in response.text  # checkout-api push count


def test_dashboard_is_read_only(client):
    for event_type, payload in EVENTS:
        post_event(client, event_type, payload)
    before = len(client.get("/events").json())
    client.get("/")
    client.get("/")
    assert len(client.get("/events").json()) == before


def test_dashboard_escapes_values():
    page = render_dashboard(
        [
            {
                "service": "svc",
                "repository": "org/<b>repo</b>",
                "event_count": 1,
                "push_count": 1,
                "deployment_count": 0,
                "last_activity": "2026-11-12T09:30:00Z",
                "last_deployment_environment": None,
                "last_deployment_status": None,
            }
        ],
        [
            {
                "service": "svc",
                "event_type": "push",
                "summary": "pushed <script>alert(1)</script>",
                "created_at": "2026-11-12T09:30:00Z",
                "received_at": "2026-11-12T09:30:01Z",
            }
        ],
    )
    assert "<b>repo</b>" not in page
    assert "&lt;b&gt;repo&lt;/b&gt;" in page
    assert "<script>" not in page
    assert "&lt;script&gt;" in page
