"""Forward-only collection from the SolarAssistant device REST API."""
from __future__ import annotations

import base64
import json
import logging
import math
import time
from datetime import UTC, date, datetime, timedelta
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

TOPICS = {
    "total/load_energy": "load",
    "total/grid_energy_in": "grid",
    "total/pv_energy": "solar_pv",
    "total/grid_energy_out": "grid_exported",
    "total/battery_energy_in": "battery_charged",
    "total/battery_energy_out": "battery_discharged",
}
REQUIRED = {"load", "grid", "solar_pv"}


def counters(payload):
    values = {}
    if not isinstance(payload, list):
        raise ValueError("expected a metrics array")
    for metric in payload:
        if not isinstance(metric, dict):
            raise ValueError("invalid energy metric")
        key = TOPICS.get(metric.get("topic"))
        if key is None:
            continue
        value = metric.get("value")
        if (metric.get("unit") != "kWh" or type(value) not in (int, float)
                or not math.isfinite(value) or value < 0 or key in values):
            raise ValueError(f"invalid or duplicate {key} energy counter")
        values[key] = value
    if not REQUIRED <= values.keys():
        raise ValueError("missing required load, grid import or PV energy")
    return values


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # Never forward the device's Basic credentials to a redirect.


def cycle(day: date, reset: str):
    if reset == "daily":
        return day
    if reset == "weekly":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1)


def increments(previous, now, values, reset, gap_seconds):
    """Yield measured increments by local date; never spread an outage over days."""
    today = now.date()
    if previous is None:
        yield today, {key: 0 for key in values}, True
        return
    before, old = previous
    before = before.astimezone(now.tzinfo)
    yesterday = before.date()
    elapsed = now.timestamp() - before.timestamp()
    if elapsed <= 0:
        raise ValueError("device poll time did not advance")
    gap = elapsed > gap_seconds
    changed_cycle = cycle(today, reset) != cycle(yesterday, reset)
    reset_in_day = any(values[k] < old[k] for k in values.keys() & old.keys())
    delta = {k: max(0, v - old.get(k, v)) for k, v in values.items()}
    if yesterday == today:
        yield today, delta, gap or reset_in_day
        return
    if changed_cycle or gap or (today - yesterday).days != 1:
        yield yesterday, {}, True
        since_midnight = changed_cycle and cycle(today, reset) == today
        yield today, (values if since_midnight else {k: 0 for k in values}), not since_midnight
        return
    # Adjacent polls straddling midnight: distribute only this short interval.
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    fraction = (midnight.timestamp() - before.timestamp()) / elapsed
    earlier = {k: round(v * fraction, 9) for k, v in delta.items()}
    yield yesterday, earlier, reset_in_day
    yield today, {k: v - earlier[k] for k, v in delta.items()}, reset_in_day


def collect(config, store, logger: logging.Logger):
    zone = config.timezone or store.service_status().get("gateway_timezone")
    if zone:
        zone = ZoneInfo(zone)
    else:
        with open("/etc/localtime", "rb") as localtime:
            zone = ZoneInfo.from_file(localtime, key="system local time")
    token = base64.b64encode(("admin:" + config.password).encode()).decode()
    request = Request(config.base_url + "/api/v1/metrics?topic=total/*energy*",
                      headers={"Authorization": "Basic " + token, "User-Agent": config.user_agent})
    opener = build_opener(NoRedirect())
    failures = 0
    interval = max(1, config.refresh_interval)
    store.set_metrics_status(connected=False, topic="total/*energy*", ws_url=None,
                             base_url=config.base_url, page_url=None, root_id=None)
    while True:
        try:
            with opener.open(request, timeout=config.connect_timeout) as response:
                values = counters(json.load(response))
            now = datetime.now(UTC)
            local = now.astimezone(zone)
            store.record_counters(local, values, config.reset_period, max(60, 3 * interval))
            store.set_metrics_status(connected=True, last_message_at=now.isoformat(), last_error=None,
                                     reconnect_attempts=0, gateway_timezone=str(zone or local.tzinfo))
            failures = 0
        except (OSError, ValueError, TypeError, KeyError) as exc:
            failures += 1
            store.set_metrics_status(connected=False, last_error=str(exc), reconnect_attempts=failures)
            logger.warning("REST metrics unavailable: %s", exc)
        time.sleep(max(1, config.reconnect_delay) if failures else interval)
