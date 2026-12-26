import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from sample_events import EVENTS  # noqa: E402

import developer_intelligence.main as main_module  # noqa: E402
from developer_intelligence.metrics import compute_metrics, format_lead_time  # noqa: E402
from developer_intelligence.store import Store  # noqa: E402


@pytest.fixture()
def client():
    main_module.store = Store(":memory:")
    return TestClient(main_module.app)


def post_event(client, event_type, payload):
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "X-GitHub-Event": event_type}
    return client.post("/webhooks/github", content=body, headers=headers)


def seed(client):
    for event_type, payload in EVENTS:
        post_event(client, event_type, payload)


def event(event_type, created_at, ref="main", status=None):
    return {
        "service": "svc",
        "repository": "org/svc",
        "event_type": event_type,
        "actor": "dev",
        "summary": "synthetic",
        "ref": ref,
        "environment": "production" if event_type == "deployment" else None,
        "status": status,
        "created_at": created_at,
        "received_at": created_at,
    }


def test_format_lead_time():
    assert format_lead_time(None) == ""
    assert format_lead_time(45) == "45s"
    assert format_lead_time(2280) == "38m"
    assert format_lead_time(74340) == "20h 39m"
    assert format_lead_time(90000) == "1d 1h"


def test_frequency_counts_non_failure_deployments():
    events = [
        event("push", "2026-11-10T10:00:00Z"),
        event("deployment", "2026-11-10T11:00:00Z", status="success"),
        event("deployment", "2026-11-10T12:00:00Z", status="failure"),
        event("deployment", "2026-11-10T13:00:00Z"),
    ]
    metrics = compute_metrics(events)
    assert metrics["deployments_in_window"] == 2
    assert metrics["deployment_frequency_per_day"] == 0.29


def test_median_lead_time_uses_main_pushes_only():
    events = [
        event("push", "2026-11-10T10:00:00Z", ref="fix/branch"),
        event("push", "2026-11-10T10:00:00Z"),
        event("push", "2026-11-10T12:00:00Z"),
        event("deployment", "2026-11-10T13:00:00Z", status="success"),
        event("push", "2026-11-10T14:00:00Z"),
    ]
    metrics = compute_metrics(events)
    assert metrics["lead_time_samples"] == 2
    assert metrics["median_lead_time_seconds"] == 7200
    assert metrics["pushes_without_deployment"] == 1


def test_window_cutoff_excludes_old_events():
    events = [
        event("push", "2026-11-01T10:00:00Z"),
        event("deployment", "2026-11-01T11:00:00Z", status="success"),
        event("push", "2026-11-09T10:00:00Z"),
        event("deployment", "2026-11-09T11:00:00Z", status="success"),
    ]
    metrics = compute_metrics(events)
    assert metrics["window_end"] == "2026-11-09T11:00:00Z"
    assert metrics["deployments_in_window"] == 1
    assert metrics["lead_time_samples"] == 1
    assert metrics["median_lead_time_seconds"] == 3600


def test_no_deployments_returns_zeros():
    events = [event("push", "2026-11-10T10:00:00Z")]
    metrics = compute_metrics(events)
    assert metrics["deployments_in_window"] == 0
    assert metrics["deployment_frequency_per_day"] == 0.0
    assert metrics["median_lead_time_seconds"] is None
    assert metrics["lead_time_samples"] == 0
    assert metrics["pushes_without_deployment"] == 1


def test_empty_events():
    metrics = compute_metrics([])
    assert metrics["window_end"] is None
    assert metrics["deployments_in_window"] == 0
    assert metrics["median_lead_time_seconds"] is None


def test_metrics_endpoint_seeded_checkout(client):
    seed(client)
    response = client.get("/services/checkout-api/metrics")
    assert response.status_code == 200
    metrics = response.json()
    assert metrics["window_end"] == "2026-11-11T09:12:00Z"
    assert metrics["deployments_in_window"] == 2
    assert metrics["deployment_frequency_per_day"] == 0.29
    assert metrics["median_lead_time_seconds"] == 2280
    assert metrics["lead_time_samples"] == 1
    assert metrics["pushes_without_deployment"] == 1


def test_metrics_endpoint_seeded_storefront_and_billing(client):
    seed(client)
    storefront = client.get("/services/storefront-web/metrics").json()
    assert storefront["deployments_in_window"] == 1
    assert storefront["deployment_frequency_per_day"] == 0.14
    assert storefront["median_lead_time_seconds"] == 74340
    assert storefront["lead_time_samples"] == 1
    billing = client.get("/services/billing-worker/metrics").json()
    assert billing["deployments_in_window"] == 0
    assert billing["deployment_frequency_per_day"] == 0.0
    assert billing["median_lead_time_seconds"] is None
    assert billing["lead_time_samples"] == 0
    assert billing["pushes_without_deployment"] == 1


def test_metrics_endpoint_unknown_404(client):
    assert client.get("/services/nope/metrics").status_code == 404


def test_service_detail_includes_metrics(client):
    seed(client)
    detail = client.get("/services/checkout-api").json()
    assert detail["metrics"]["deployments_in_window"] == 2
    assert detail["metrics"]["median_lead_time_seconds"] == 2280


def test_dashboard_shows_metrics(client):
    seed(client)
    response = client.get("/")
    assert response.status_code == 200
    assert "Deploys/day (7d)" in response.text
    assert "Median lead time" in response.text
    assert "<td>0.29</td>" in response.text
    assert "38m" in response.text
    assert "20h 39m" in response.text
