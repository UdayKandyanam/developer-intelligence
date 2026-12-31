# Developer Intelligence Platform

A small event-driven pipeline I built to answer a simple question: what is happening across my services right now? GitHub sends webhook events, the service normalizes them into one store, and a read API serves a per-service view of recent activity: pushes, deployments, and the last deployment result. A metrics endpoint reports deployment frequency and lead time per service over the trailing seven days.

All sample data is synthetic. The repositories (checkout-api, storefront-web, billing-worker), the orgs, and the people in the seed data are invented.

## How it fits together

```
GitHub webhook (push, deployment, repository)
        |
        v
POST /webhooks/github  ->  verify signature (when a secret is set)
        |
        v
Normalize: service name from the repository, one summary sentence per event
        |
        v
Store: one row per event in SQLite, or in Postgres when DATABASE_URL is set
        |
        v
Read API: GET /services, GET /services/{name}, GET /events
```

## Quick start

You need Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn developer_intelligence.main:app --port 8000
```

In a second terminal, load the synthetic sample events:

```bash
python scripts/seed.py
```

Captured from a real run of the seed script:

```text
repository   acme-platform/checkout-api          -> stored
repository   acme-platform/storefront-web        -> stored
repository   northwind-labs/billing-worker       -> stored
push         acme-platform/checkout-api          -> stored
push         acme-platform/storefront-web        -> stored
push         northwind-labs/billing-worker       -> stored
deployment   acme-platform/checkout-api          -> stored
deployment   acme-platform/checkout-api          -> stored
push         acme-platform/checkout-api          -> stored
deployment   acme-platform/storefront-web        -> stored
push         northwind-labs/billing-worker       -> stored
deployment   northwind-labs/billing-worker       -> stored
push         acme-platform/storefront-web        -> stored
Sent 13 events to http://127.0.0.1:8000
```

Then read the API:

```bash
curl http://127.0.0.1:8000/services
```

```json
[
    {
        "service": "billing-worker",
        "repository": "northwind-labs/billing-worker",
        "event_count": 4,
        "push_count": 2,
        "deployment_count": 1,
        "last_activity": "2026-11-12T09:30:00Z",
        "last_deployment_environment": "production",
        "last_deployment_status": "failure",
        "metrics": {
            "window_days": 7,
            "window_end": "2026-11-12T09:30:00Z",
            "deployments_in_window": 0,
            "deployment_frequency_per_day": 0.0,
            "median_lead_time_seconds": null,
            "lead_time_samples": 0,
            "pushes_without_deployment": 1
        }
    },
    {
        "service": "checkout-api",
        "repository": "acme-platform/checkout-api",
        "event_count": 5,
        "push_count": 2,
        "deployment_count": 2,
        "last_activity": "2026-11-11T09:12:00Z",
        "last_deployment_environment": "production",
        "last_deployment_status": "success",
        "metrics": {
            "window_days": 7,
            "window_end": "2026-11-11T09:12:00Z",
            "deployments_in_window": 2,
            "deployment_frequency_per_day": 0.29,
            "median_lead_time_seconds": 2280,
            "lead_time_samples": 1,
            "pushes_without_deployment": 1
        }
    },
    {
        "service": "storefront-web",
        "repository": "acme-platform/storefront-web",
        "event_count": 4,
        "push_count": 2,
        "deployment_count": 1,
        "last_activity": "2026-11-12T13:18:00Z",
        "last_deployment_environment": "production",
        "last_deployment_status": "success",
        "metrics": {
            "window_days": 7,
            "window_end": "2026-11-12T13:18:00Z",
            "deployments_in_window": 1,
            "deployment_frequency_per_day": 0.14,
            "median_lead_time_seconds": 74340,
            "lead_time_samples": 1,
            "pushes_without_deployment": 1
        }
    }
]
```

One service in detail, with its 20 most recent events:

```bash
curl http://127.0.0.1:8000/services/checkout-api
```

Filtered events, for example the failed billing-worker deployment:

```bash
curl "http://127.0.0.1:8000/events?service=billing-worker&type=deployment"
```

```json
[
    {
        "id": 12,
        "service": "billing-worker",
        "repository": "northwind-labs/billing-worker",
        "event_type": "deployment",
        "actor": "lena-builds",
        "summary": "Deployment of billing-worker to production finished with status failure",
        "ref": "main",
        "environment": "production",
        "status": "failure",
        "created_at": "2026-11-12T09:30:00Z",
        "received_at": "2026-11-13T19:49:19+00:00"
    }
]
```

## Dashboard

The root route renders the same data as a plain HTML page: one row per service with counts and the last deployment, then the 10 most recent events. It reads from the store and writes nothing.

```bash
curl http://127.0.0.1:8000/
```

Captured from a real run against the seeded data (the services table; the page continues with a recent events table in the same shape):

```html
<h2>Services</h2>
<table>
<tr><th>Service</th><th>Repository</th><th>Events</th><th>Pushes</th><th>Deployments</th><th>Last activity</th><th>Last deployment</th><th>Deploys/day (7d)</th><th>Median lead time</th></tr>
<tr><td>billing-worker</td><td>northwind-labs/billing-worker</td><td>4</td><td>2</td><td>1</td><td>2026-11-12T09:30:00Z</td><td class="status-failure">production (failure)</td><td>0.00</td><td></td></tr>
<tr><td>checkout-api</td><td>acme-platform/checkout-api</td><td>5</td><td>2</td><td>2</td><td>2026-11-11T09:12:00Z</td><td class="status-success">production (success)</td><td>0.29</td><td>38m</td></tr>
<tr><td>storefront-web</td><td>acme-platform/storefront-web</td><td>4</td><td>2</td><td>1</td><td>2026-11-12T13:18:00Z</td><td class="status-success">production (success)</td><td>0.14</td><td>20h 39m</td></tr>
</table>
```

The page is built with the standard library `html` module only, no template dependency. Every value is escaped, so a repository or summary containing markup renders as text, and a failed deployment shows in red through the `status-failure` class. With no events stored, the page says so instead of showing empty tables.

## Metrics

`GET /services/{name}/metrics` reports deployment frequency and lead time for one service, computed from the events already in the store. Both numbers cover the trailing seven days ending at the service's most recent event, not at the current clock, so seeded data shows real numbers instead of zeros. A deployment counts toward frequency unless its status is recorded as a failure; a plain deployment event with no status still counts. Lead time is the time from a push on main to the next counted deployment after it, and the median is reported in seconds. Pushes on other branches are left out, since the store cannot tell whether that branch was ever merged, and a push with no later deployment is counted in `pushes_without_deployment` instead of getting a lead time. The same two numbers appear in the dashboard table and in each service's `metrics` field.

```bash
curl http://127.0.0.1:8000/services/checkout-api/metrics
```

```json
{
    "window_days": 7,
    "window_end": "2026-11-11T09:12:00Z",
    "deployments_in_window": 2,
    "deployment_frequency_per_day": 0.29,
    "median_lead_time_seconds": 2280,
    "lead_time_samples": 1,
    "pushes_without_deployment": 1
}
```

checkout-api deployed twice in the window, once to staging and once to production, so it shows 0.29 deploys per day. Its one measured push took 38 minutes to reach a deployment. billing-worker shows the other side: its only deployment in the window failed, so frequency is 0 and there is no median lead time to report.

## Postgres storage

The same store interface runs against Postgres when DATABASE_URL is set. Install the postgres extra, point the variable at the database, and start the server the same way:

```bash
pip install -e ".[postgres]"
DATABASE_URL=postgresql://devintel:devintel@127.0.0.1:5432/devintel_demo uvicorn developer_intelligence.main:app --port 8000
```

The seed script and the read API work unchanged. Captured from a real run against Postgres 16, seeded the same way as the SQLite quick start:

```bash
python scripts/seed.py
curl http://127.0.0.1:8000/services/checkout-api/metrics
```

```text
Sent 13 events to http://127.0.0.1:8000
```

```json
{
    "window_days": 7,
    "window_end": "2026-11-11T09:12:00Z",
    "deployments_in_window": 2,
    "deployment_frequency_per_day": 0.29,
    "median_lead_time_seconds": 2280,
    "lead_time_samples": 1,
    "pushes_without_deployment": 1
}
```

The numbers match the SQLite run exactly, which is the point: the store changed, the answers did not. A direct check on the database confirms the 13 events landed in Postgres:

```text
$ psql -d devintel_demo -t -c "SELECT count(*) FROM events;"
    13
```

The Postgres store lives in `developer_intelligence/postgres_store.py`, beside the SQLite store in `store.py`. Both expose add_event, list_events, list_services, service_metrics, and get_service with the same shapes. The only SQL differences are the ones Postgres forces: `%s` placeholders, an identity column with RETURNING id, and COUNT FILTER for the service counts. The Postgres tests in `tests/test_postgres_store.py` run against a real server and skip when `DEVELOPER_INTELLIGENCE_TEST_DATABASE_URL` is unset, so the default suite stays server-free. One connection per store, autocommit on, no pool: fine for a demo, not for real traffic.

## Endpoints

| Route | What it returns |
| --- | --- |
| GET / | Dashboard page: services table and 10 most recent events |
| GET /health | {"status": "ok"} |
| POST /webhooks/github | Stores one event, or returns a clear ignored response |
| GET /services | Every known service with counts and last deployment |
| GET /services/{name} | One service plus its 20 most recent events (404 when unknown) |
| GET /services/{name}/metrics | Deployment frequency and lead time for one service (404 when unknown) |
| GET /events | Most recent 50 events, optional service and type filters |

The webhook endpoint reads the event type from the X-GitHub-Event header. It handles push, deployment, and repository events. For repository events only the created action is stored; other actions get an ignored response that says why. Unknown event types get the same treatment.

## Design choices

**SQLite by default, Postgres when DATABASE_URL is set.** Storage uses the standard library sqlite3 module unless DATABASE_URL is set, in which case the same interface runs against Postgres through psycopg (install with `pip install -e ".[postgres]"`). The schema is the same table in both: one row per event, an index on service. The Postgres queries differ only where the two databases differ: `%s` placeholders, an identity column with RETURNING id instead of AUTOINCREMENT, and COUNT FILTER for the service counts. Set DATABASE_PATH to choose the SQLite file; it defaults to events.db. The limits below still apply to either store: one connection per store, no pool, so this is a demo setup, not a production one.

**Signature verification.** When the WEBHOOK_SECRET environment variable is set, every webhook must carry a valid X-Hub-Signature-256 HMAC header or it is rejected with 401. When the variable is unset, signatures are not checked. That is convenient on a laptop and unsafe on a public URL, so set the secret anywhere beyond local testing. The seed script signs its payloads when the same variable is set in its environment.

**Service derived from repository.** The service name is the repository name, and the full org and repository pair is stored alongside it. That keeps ingestion dumb: no registry to maintain before the first event arrives, and a repository created event registers the service on its own.

**One summary sentence per event.** Each stored event carries a plain sentence, such as "priya-dev pushed 2 commits to main on checkout-api". The read API stays simple, and the sentence is what a dashboard or a chat notification would show anyway.

## Limits

- No authentication on the read API. It is a local and demo tool in this version.
- Duplicate deliveries are stored twice. GitHub can redeliver webhooks, and this version does not deduplicate on a delivery id.
- Deployment status is only present when the payload carries a deployment_status block; a plain deployment event records the environment and leaves status empty.
- One process, one database connection, no pool. Fine for a demo, not for real traffic.

## Tests

```bash
pytest
```

35 tests cover signature accept and reject, one test per event type, the ignored responses, the services view against the full seed set, service detail, the 404 case, the event filters, and the dashboard page: seeded services and counts, the empty store, the read-only check, and HTML escaping. The metrics tests cover the frequency count, the median lead time, the seven day window cutoff, branch pushes left out of lead time, pushes with no later deployment, the empty store, the metrics endpoint against the seeded data for all three services, the 404 case, metrics in the service detail, and the metrics columns on the dashboard. The Postgres tests cover the same store behavior against a real server: the add and list round trip, the service and type filters, the empty store, the service counts with the last deployment, and the seeded services and metrics through the API with the same values as the SQLite run. They skip without DEVELOPER_INTELLIGENCE_TEST_DATABASE_URL set; run them with it pointed at a throwaway database, since the fixture drops and recreates the events table there.

## Roadmap

No open items. The Postgres storage item is done; the roadmap is empty.
