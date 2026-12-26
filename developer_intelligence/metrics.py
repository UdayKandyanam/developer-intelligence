"""Deployment frequency and lead time for one service.

Both numbers come from the events already in the store, so there is no
new ingestion and no new table. The window is the trailing seven days
ending at the service's most recent event, not at the current clock:
seeded and replayed data then shows real numbers instead of zeros, and
the numbers are stable for a given set of events.

A deployment counts toward frequency unless its status is recorded as
a failure. A plain deployment event carries no status, and it still
means a deployment happened, so it counts.

Lead time is the time from a push on main to the next counted
deployment after it. Pushes on other branches are left out: the store
cannot tell whether that branch was ever merged. A push with no later
deployment is counted separately instead of being given a lead time.
"""

from datetime import datetime, timedelta

WINDOW_DAYS = 7
MAIN_BRANCH = "main"


def parse_time(value):
    """Parse an ISO timestamp, accepting the Z suffix. Returns None when
    the value is missing or does not parse."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def event_time(event):
    """The time an event happened, falling back to when it was received."""
    return parse_time(event.get("created_at")) or parse_time(event.get("received_at"))


def _median(values):
    ordered = sorted(values)
    count = len(ordered)
    middle = count // 2
    if count % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def format_lead_time(seconds):
    """Render a lead time in seconds as a short string, such as 38m or 20h 39m."""
    if seconds is None:
        return ""
    total = int(seconds)
    if total < 60:
        return f"{total}s"
    days, remainder = divmod(total, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, _seconds = divmod(remainder, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes or not parts:
        parts.append(f"{minutes}m")
    return " ".join(parts)


def compute_metrics(events, window_days=WINDOW_DAYS):
    """Compute frequency and lead time for one service from its events."""
    timed = [(event_time(event), event) for event in events]
    timed = [(when, event) for when, event in timed if when is not None]
    if not timed:
        return {
            "window_days": window_days,
            "window_end": None,
            "deployments_in_window": 0,
            "deployment_frequency_per_day": 0.0,
            "median_lead_time_seconds": None,
            "lead_time_samples": 0,
            "pushes_without_deployment": 0,
        }
    window_end = max(when for when, _ in timed)
    window_start = window_end - timedelta(days=window_days)
    deployments = sorted(
        when
        for when, event in timed
        if event.get("event_type") == "deployment" and event.get("status") != "failure"
    )
    in_window = [when for when in deployments if window_start <= when <= window_end]
    lead_times = []
    pushes_without_deployment = 0
    for when, event in timed:
        if event.get("event_type") != "push" or event.get("ref") != MAIN_BRANCH:
            continue
        if when < window_start:
            continue
        later = [when_deployed for when_deployed in deployments if when_deployed >= when]
        if later:
            lead_times.append((later[0] - when).total_seconds())
        else:
            pushes_without_deployment += 1
    median = _median(lead_times) if lead_times else None
    return {
        "window_days": window_days,
        "window_end": window_end.isoformat().replace("+00:00", "Z"),
        "deployments_in_window": len(in_window),
        "deployment_frequency_per_day": round(len(in_window) / window_days, 2),
        "median_lead_time_seconds": int(median) if median is not None else None,
        "lead_time_samples": len(lead_times),
        "pushes_without_deployment": pushes_without_deployment,
    }
