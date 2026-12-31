"""Postgres storage behind the same interface as the SQLite Store.

The public methods match Store in store.py exactly: add_event,
list_events, list_services, service_metrics, and get_service return the
same shapes, so the read API and the dashboard work unchanged whichever
store is in use. The SQL is Postgres, so placeholders are %s, the id
comes from an identity column, and the service counts use COUNT FILTER.

psycopg is an optional dependency: install the project with the postgres
extra, ``pip install -e ".[postgres]"``, and point DATABASE_URL at the
database. Without psycopg, importing this module fails with a plain
message instead of an ImportError at package import time.
"""

from .metrics import compute_metrics
from .store import utc_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    service TEXT NOT NULL,
    repository TEXT NOT NULL,
    event_type TEXT NOT NULL,
    actor TEXT,
    summary TEXT NOT NULL,
    ref TEXT,
    environment TEXT,
    status TEXT,
    created_at TEXT,
    received_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_service ON events (service);
"""


class PostgresStore:
    """Postgres storage. One connection per store, autocommit on, which
    matches the SQLite store committing after each write. A connection
    pool belongs here before this serves real traffic."""

    def __init__(self, dsn):
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError:
            raise RuntimeError(
                "Postgres storage needs psycopg: pip install -e \".[postgres]\""
            ) from None
        self.conn = psycopg.connect(dsn, autocommit=True, row_factory=dict_row)
        with self.conn.cursor() as cur:
            cur.execute(SCHEMA)

    def add_event(self, event):
        with self.conn.cursor() as cur:
            row = cur.execute(
                """
                INSERT INTO events
                    (service, repository, event_type, actor, summary, ref,
                     environment, status, created_at, received_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    event["service"],
                    event["repository"],
                    event["event_type"],
                    event.get("actor"),
                    event["summary"],
                    event.get("ref"),
                    event.get("environment"),
                    event.get("status"),
                    event.get("created_at"),
                    utc_now(),
                ),
            ).fetchone()
        return row["id"]

    def list_events(self, service=None, event_type=None, limit=50):
        query = "SELECT * FROM events"
        clauses, params = [], []
        if service:
            clauses.append("service = %s")
            params.append(service)
        if event_type:
            clauses.append("event_type = %s")
            params.append(event_type)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY id DESC LIMIT %s"
        params.append(limit)
        with self.conn.cursor() as cur:
            return cur.execute(query, params).fetchall()

    def list_services(self):
        with self.conn.cursor() as cur:
            rows = cur.execute(
                """
                SELECT service,
                       MAX(repository) AS repository,
                       COUNT(*) AS event_count,
                       COUNT(*) FILTER (WHERE event_type = 'push') AS push_count,
                       COUNT(*) FILTER (WHERE event_type = 'deployment') AS deployment_count,
                       MAX(COALESCE(created_at, received_at)) AS last_activity
                FROM events
                GROUP BY service
                ORDER BY service
                """
            ).fetchall()
        services = []
        for row in rows:
            service = dict(row)
            service.update(self._last_deployment(service["service"]))
            service["metrics"] = self.service_metrics(service["service"])
            services.append(service)
        return services

    def service_metrics(self, name, window_days=7):
        """Deployment frequency and lead time for one service, or None
        when the service has no events."""
        with self.conn.cursor() as cur:
            rows = cur.execute(
                "SELECT * FROM events WHERE service = %s ORDER BY id", (name,)
            ).fetchall()
        if not rows:
            return None
        return compute_metrics([dict(row) for row in rows], window_days)

    def get_service(self, name):
        for service in self.list_services():
            if service["service"] == name:
                service["recent_events"] = self.list_events(service=name, limit=20)
                return service
        return None

    def _last_deployment(self, service):
        with self.conn.cursor() as cur:
            row = cur.execute(
                """
                SELECT environment, status FROM events
                WHERE service = %s AND event_type = 'deployment'
                ORDER BY id DESC LIMIT 1
                """,
                (service,),
            ).fetchone()
        if row is None:
            return {"last_deployment_environment": None, "last_deployment_status": None}
        return {
            "last_deployment_environment": row["environment"],
            "last_deployment_status": row["status"],
        }
