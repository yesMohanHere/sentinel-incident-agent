"""The platform's standing alert policies.

One fault usually trips several policies. They are evaluated over the simulated
telemetry, the same way for every scenario, so related alerts follow from the
system's behaviour. One unrelated housekeeping notice is added per world: the
investigator has to rule it out.
"""

from __future__ import annotations

import random
import zlib
from datetime import datetime, timedelta

from .world import World, iso, parse_ts

# policy, metric, resource, threshold, unit, consecutive 5-minute points, label
POLICIES = [
    ("mart.delivery_kpis freshness SLA", "custom.googleapis.com/table/freshness_minutes", "bq/mart.delivery_kpis", 90, "minutes", 2, "P1"),
    ("mart.fct_shipments freshness", "custom.googleapis.com/table/freshness_minutes", "bq/mart.fct_shipments", 90, "minutes", 2, "P2"),
    ("raw.scan_events ingest freshness", "custom.googleapis.com/table/freshness_minutes", "bq/raw.scan_events", 30, "minutes", 2, "P1"),
    ("scan-stream system lag", "dataflow.googleapis.com/job/system_lag", "dataflow/scan-stream", 600, "seconds", 2, "P2"),
    ("scan-events subscription backlog age", "pubsub.googleapis.com/subscription/oldest_unacked_message_age", "pubsub/scan-events", 600,
     "seconds", 2, "P2"),
    ("scan-ingestor cursor lag", "logging.googleapis.com/user/ingestor_cursor_lag_seconds", "cloudrun/scan-ingestor", 900, "seconds", 2, "P2"),
    ("orders CDC freshness", "datastream.googleapis.com/stream/freshness_seconds", "datastream/orders-cdc", 1800, "seconds", 2, "P2"),
    ("shipment_marts run duration", "composer.googleapis.com/workflow/run_duration", "composer/shipment_marts", 1800, "seconds", 1, "P3"),
]


def _alert(policy: str, fired: datetime, resource: str, label: str, **rest: object) -> dict:
    return {"alert_id": f"ALR-{fired.strftime('%m%d%H%M')}-{zlib.crc32(policy.encode()) % 997:03d}", "source": "Cloud Monitoring",
            "policy": policy, "fired_at": iso(fired), "resource": resource, "monitoring_priority_label": label, **rest}


def related_alerts(w: World, primary: dict, onset: datetime, seed: int) -> tuple[list[dict], list[str], list[str]]:
    """(alerts other than `primary`, ids caused by the fault, ids that are unrelated)."""
    found: list[dict] = []
    for policy, metric, resource, limit, unit, sustain, label in POLICIES:
        run = 0
        for t, v in sorted(p for p in w.metrics.get((metric, resource), []) if p[0] >= onset):
            run = run + 1 if v > limit else 0
            if run == sustain:
                found.append(_alert(policy, t + timedelta(minutes=1), resource, label, metric=metric, observed_value=round(v, 1),
                                    condition=f"value > {limit} {unit}", description=f"{policy}: threshold crossed."))
                break
    failed: dict[str, dict] = {}
    for r in sorted((r for r in w.runs if r["state"] == "failed" and r.get("end") and parse_ts(r["end"]) >= onset), key=lambda r: r["end"]):
        failed.setdefault(f"{r['dag_id']}.{r['task_id']}", r)
    for name, r in failed.items():
        found.append(_alert(f"Composer task failure: {name}", parse_ts(r["end"]) + timedelta(minutes=1), f"composer/{r['dag_id']}", "P2",
                            condition="task instance reached state 'failed'", description=f"Task {name} failed (run_id {r['run_id']})."))
    same = [a for a in found if parse_ts(a["fired_at"]) <= w.t_end
            and (a["policy"], a["resource"]) != (primary["policy"], primary["resource"])]
    rng = random.Random(seed * 7919)
    fired = parse_ts(primary["fired_at"]) - timedelta(minutes=rng.randint(5, 50))
    notice = _alert("TLS certificate expiry notice", fired, "cloudrun/eta-api", "P4", condition="days to expiry < 21", observed_value=20,
                    description="The managed certificate of the ETA API custom domain expires in 20 days. Renewal is automatic.")
    alerts = sorted([*same, notice], key=lambda a: a["fired_at"])
    return alerts, [a["alert_id"] for a in same], [notice["alert_id"]]
