"""Read-only dashboard page.

The page renders the services view and the most recent events as plain
HTML. It builds the page from strings with the standard library html
module, so the service needs no template dependency, and it writes
nothing: every value on the page comes from a read of the store.
"""

import html

from .metrics import format_lead_time

_CSS = """
body { font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 960px;
       padding: 0 1rem; color: #111; }
h1 { font-size: 1.4rem; }
h2 { font-size: 1.1rem; margin-top: 2rem; }
table { border-collapse: collapse; width: 100%; }
th, td { border: 1px solid #ccc; padding: 0.4rem 0.6rem; text-align: left;
         font-size: 0.9rem; }
th { background: #eee; }
td.status-failure { color: #a00; font-weight: bold; }
td.status-success { color: #060; }
p.note { color: #555; font-size: 0.9rem; }
"""


def _esc(value):
    if value is None:
        return ""
    return html.escape(str(value))


def _deployment_cell(service):
    env = service.get("last_deployment_environment")
    status = service.get("last_deployment_status")
    if not env:
        return "<td></td>"
    text = env if not status else f"{env} ({status})"
    cls = f' class="status-{_esc(status)}"' if status in ("success", "failure") else ""
    return f"<td{cls}>{_esc(text)}</td>"


def _metrics_cells(service):
    metrics = service.get("metrics") or {}
    frequency = metrics.get("deployment_frequency_per_day")
    frequency_cell = f"{frequency:.2f}" if frequency is not None else ""
    lead_time = format_lead_time(metrics.get("median_lead_time_seconds"))
    return f"<td>{_esc(frequency_cell)}</td><td>{_esc(lead_time)}</td>"


def render_dashboard(services, events):
    """Render the dashboard page for the given services and recent events."""
    if services:
        rows = "\n".join(
            "<tr>"
            f"<td>{_esc(s['service'])}</td>"
            f"<td>{_esc(s['repository'])}</td>"
            f"<td>{s['event_count']}</td>"
            f"<td>{s['push_count']}</td>"
            f"<td>{s['deployment_count']}</td>"
            f"<td>{_esc(s.get('last_activity'))}</td>"
            f"{_deployment_cell(s)}"
            f"{_metrics_cells(s)}"
            "</tr>"
            for s in services
        )
        services_table = (
            "<table>\n"
            "<tr><th>Service</th><th>Repository</th><th>Events</th>"
            "<th>Pushes</th><th>Deployments</th><th>Last activity</th>"
            "<th>Last deployment</th><th>Deploys/day (7d)</th>"
            "<th>Median lead time</th></tr>\n"
            f"{rows}\n</table>"
        )
    else:
        services_table = "<p>No events stored yet. Send a webhook or run scripts/seed.py.</p>"

    if events:
        rows = "\n".join(
            "<tr>"
            f"<td>{_esc(e.get('created_at') or e.get('received_at'))}</td>"
            f"<td>{_esc(e['service'])}</td>"
            f"<td>{_esc(e['event_type'])}</td>"
            f"<td>{_esc(e['summary'])}</td>"
            "</tr>"
            for e in events
        )
        events_table = (
            "<table>\n"
            "<tr><th>Time</th><th>Service</th><th>Type</th><th>Summary</th></tr>\n"
            f"{rows}\n</table>"
        )
    else:
        events_table = "<p>No events stored yet.</p>"

    return (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<title>Developer Intelligence</title>\n"
        f"<style>{_CSS}</style>\n</head>\n<body>\n"
        "<h1>Developer Intelligence</h1>\n"
        "<p class=\"note\">Read-only view of recent activity across services. "
        "Data comes from the same store as the read API.</p>\n"
        "<h2>Services</h2>\n"
        f"{services_table}\n"
        "<h2>Recent events</h2>\n"
        f"{events_table}\n"
        "</body>\n</html>\n"
    )
