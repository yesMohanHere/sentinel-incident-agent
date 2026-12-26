"""Simulation of a healthy shipment data platform, with fault hooks.

The simulator steps through time in 5-minute ticks and produces mutually
consistent telemetry (logs, metrics, task runs, BigQuery jobs) and warehouse
data. Faults never edit the output afterwards; instead they change the
`Effects` knobs before the simulation runs, so every symptom a fault causes
is a natural consequence of the simulated system's behaviour.
"""

from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable

from .repo_files import INITIAL_FILES
from .world import UTC, Commit, Table, World, iso, minutes

STEP = timedelta(minutes=5)
JOB_TIMEOUT = timedelta(minutes=30)
PROJECT = "nw-data-prod"

FACILITIES = {  # code -> UTC offset hours
    "ATL": -5.0, "MEM": -6.0, "LAX": -8.0, "ORD": -6.0, "EWR": -5.0,
    "DEL": 5.5, "BOM": 5.5, "FRA": 1.0, "CDG": 1.0, "HKG": 8.0,
}
SERVICE_LEVELS = {"EXPRESS": 24, "PRIORITY": 36, "GROUND": 60}
COUNTRIES = ["US", "IN", "DE", "FR", "CN", "MX", "GB"]

ENGINEERS = [
    "Priya Raman <priya.raman@northwind.example.com>",
    "Diego Alvarez <diego.alvarez@northwind.example.com>",
    "Mei Chen <mei.chen@northwind.example.com>",
    "Tom Okafor <tom.okafor@northwind.example.com>",
    "Sara Lindqvist <sara.lindqvist@northwind.example.com>",
]
TF_BOT = "platform-infra-ci <terraform-ci@nw-data-prod.iam.gserviceaccount.com>"


def always(v):
    return lambda *a, **k: v


@dataclass
class Effects:
    """Knobs that faults turn. Every callable receives the current tick time."""

    # scan-ingestor / carrier API
    api_status: Callable[[datetime], int] = always(200)              # HTTP status the carrier API returns
    api_fetch_cap: Callable[[datetime], int] = always(10**9)        # max events fetchable per poll (rate limiting)
    api_error_detail: Callable[[datetime], str] = always("")
    dup_fraction: Callable[[datetime], float] = always(0.0)          # source re-sends events (same event_id)
    ts_shift_bug: Callable[[datetime], bool] = always(False)         # ingestor drops the UTC offset
    # Dataflow
    dataflow_max_workers: Callable[[datetime], int] = always(10)
    # Datastream CDC
    cdc_stalled: Callable[[datetime], bool] = always(False)
    cdc_error: Callable[[datetime], str] = always("")
    # Composer / BigQuery
    task_error: Callable[[str, str, datetime], str | None] = always(None)  # (dag, task, t) -> error message
    task_duration_factor: Callable[[str, str, datetime], float] = always(1.0)
    bq_transient_error_rate: Callable[[datetime], float] = always(0.0)
    reservation_slots: Callable[[datetime], int] = always(500)
    fct_lookback_hours: Callable[[datetime], float] = always(96.0)  # effective lookback of fct_shipments SQL
    # partner manifest
    manifest_header: Callable[[date], list[str]] = always(
        ["manifest_date", "tracking_id", "hs_code", "declared_value_usd", "origin_country", "dest_country"]
    )
    manifest_deleted_before_load: Callable[[date], bool] = always(False)  # object removed (e.g. lifecycle) before load
    manifest_arrival_delay_min: Callable[[date], float] = always(0.0)
    # monitoring
    logging_gap: Callable[[datetime], bool] = always(False)  # log sink outage: entries dropped


@dataclass
class Order:
    order_id: str
    tracking_id: str
    created: datetime
    service_level: str
    promised: datetime
    email: str
    phone: str
    origin: str
    dest: str
    events: list[tuple[datetime, str, str]] = field(default_factory=list)  # (ts, type, facility)


class Simulation:
    def __init__(self, seed: int, t_end: datetime, days: int = 3, effects: Effects | None = None):
        self.rng = random.Random(seed)
        self.t_end = t_end
        self.t_start = t_end - timedelta(days=days)
        self.fx = effects or Effects()
        self.w = World(platform="Northwind Logistics shipment data platform (GCP project nw-data-prod)",
                       t_start=self.t_start, t_end=t_end)
        self.orders: list[Order] = []
        self.landed_orders: dict[str, datetime] = {}  # order_id -> _cdc_ts
        self.scan_rows: list[tuple] = []
        self.dlq_rows: list[tuple] = []
        self.dq_rows: list[tuple] = []
        self.kpi_rows: list[tuple] = []
        self.manifest_rows: list[tuple] = []
        self.fct_snapshot_time: datetime | None = None
        self.fct_builds: list[tuple[datetime, datetime | None, float]] = []  # (finished, scans as of, lookback hours)
        self.fct_lookback_at_snapshot = 96.0
        self.stg_snapshot_time: datetime | None = None
        self.fct_counts: list[int] = []
        self._job_seq = 0
        self.pre_hooks: list[Callable[[Simulation], None]] = []   # run after catalog/repo exist
        self.post_hooks: list[Callable[[Simulation], None]] = []  # run after the time loop

    # ================================================================ catalog
    def build_catalog(self) -> None:
        c = [
            ("ext/trackhub-api", "external_api", "TrackHub carrier tracking API v3 (vendor)", "vendor: TrackHub", 1, [], None),
            ("secret/trackhub-api-key", "secret", "Secret Manager secret holding the TrackHub API key", "platform-infra", 1, [], None),
            ("cloudrun/scan-ingestor", "cloud_run_service", "Polls TrackHub every 5 min, publishes scan events", "ingestion", 1,
             ["ext/trackhub-api", "secret/trackhub-api-key"], "config/ingestor.yaml, ingestion/scan_ingestor/"),
            ("pubsub/scan-events", "pubsub_topic", "Topic + subscription scan-events-dataflow", "ingestion", 1, ["cloudrun/scan-ingestor"], "terraform/pubsub.tf"),
            ("dataflow/scan-stream", "dataflow_job", "Streaming Pub/Sub -> BigQuery raw.scan_events (DLQ raw.scan_events_dlq)", "ingestion", 1,
             ["pubsub/scan-events"], "dataflow/scan_stream.yaml"),
            ("bq/raw.scan_events", "bigquery_table", "Raw carrier scan events", "ingestion", 1, ["dataflow/scan-stream"], "contracts/scan_events.yaml"),
            ("cloudsql/orders-db", "cloud_sql", "Order management Postgres (OLTP)", "commerce-platform", 1, [], None),
            ("datastream/orders-cdc", "datastream", "CDC stream orders-db -> BigQuery raw.orders", "ingestion", 1, ["cloudsql/orders-db"], None),
            ("bq/raw.orders", "bigquery_table", "Orders replicated via CDC (contains customer PII)", "ingestion", 1, ["datastream/orders-cdc"], None),
            ("gcs/nw-partner-drops", "gcs_bucket", "Partner SFTP landing bucket (customs/ manifests daily ~01:30Z)", "partner-integrations", 2, [],
             "terraform/storage.tf"),
            ("composer/partner_manifest_load", "composer_dag", "Daily 02:00Z: GCS manifest -> raw.customs_manifest", "data-eng", 2,
             ["gcs/nw-partner-drops"], "dags/partner_manifest_load.py, contracts/customs_manifest.yaml"),
            ("bq/raw.customs_manifest", "bigquery_table", "Customs manifest (HS codes, declared values)", "partner-integrations", 2,
             ["composer/partner_manifest_load"], "contracts/customs_manifest.yaml"),
            ("composer/shipment_marts", "composer_dag", "Hourly at :15. stg_scans >> fct_shipments >> agg_delivery_kpis >> dq_checks >> publish_kpis",
             "data-eng", 1, ["bq/raw.scan_events", "bq/raw.orders", "bq/raw.customs_manifest", "bq-reservation/prod-batch", "iam/sa-composer", "gcp/bigquery"],
             "dags/shipment_marts.py, sql/"),
            ("bq/mart.fct_shipments", "bigquery_table", "One row per shipment", "data-eng", 1, ["composer/shipment_marts"], "sql/fct_shipments.sql"),
            ("bq/mart.delivery_kpis", "bigquery_table", "Hourly delivery KPIs (SLA: fresh within 90 min)", "data-eng", 1, ["composer/shipment_marts"],
             "sql/agg_delivery_kpis.sql"),
            ("bq/ops.dq_results", "bigquery_table", "Data-quality check results", "data-eng", 2, ["composer/shipment_marts"], "sql/dq_checks.sql"),
            ("gcp/bigquery", "managed_service", "Google BigQuery service in us-central1 (run by Google)", "vendor: Google Cloud", 1, [], None),
            ("bq-reservation/prod-batch", "bigquery_reservation", "Slot reservation used by Composer batch jobs", "platform-infra", 1, [], "terraform/bigquery.tf"),
            ("iam/sa-composer", "service_account", "sa-composer@nw-data-prod.iam.gserviceaccount.com (runs Composer BQ jobs)", "platform-infra", 1, [],
             "terraform/iam.tf"),
            ("iam/sa-ingestor", "service_account", "sa-ingestor@nw-data-prod.iam.gserviceaccount.com", "platform-infra", 1, [], "terraform/iam.tf"),
            ("looker/ontime-dashboard", "dashboard", "On-Time Delivery dashboard used by operations leadership", "analytics", 1,
             ["bq/mart.delivery_kpis"], None),
            ("cloudrun/eta-api", "cloud_run_service", "Customer-facing ETA API reading mart.fct_shipments", "customer-experience", 1,
             ["bq/mart.fct_shipments"], None),
        ]
        comps = []
        for cid, typ, desc, owner, tier, upstream, code in c:
            comps.append({"id": cid, "type": typ, "description": desc, "owner": owner, "tier": tier,
                          "upstream": upstream, **({"code": code} if code else {})})
        self.w.catalog = {
            "platform": "northwind-shipment-data-platform",
            "gcp_project": PROJECT,
            "region": "us-central1",
            "tiers": {1: "business critical: customer-facing or exec reporting, 24x7 on-call",
                      2: "important: degraded analytics, business hours response"},
            "slas": {"bq/mart.delivery_kpis": "updated within 90 minutes",
                     "bq/raw.scan_events": "ingest lag under 30 minutes",
                     "bq/raw.customs_manifest": "today's manifest loaded by 04:00Z",
                     "cloudrun/eta-api": "p95 latency < 800ms, 99.9% availability"},
            "components": comps,
        }

    # ================================================================== repo
    def build_repo(self) -> None:
        t0 = self.t_start - timedelta(days=40)
        self.w.commits.append(Commit(t0, ENGINEERS[0], "Initial import of data-platform monorepo", dict(INITIAL_FILES)))
        hist = [
            (35, 1, "dags: add retries to shipment_marts tasks", {}),
            (21, 2, "contracts: document scan_events enum values", {}),
            (14, 3, "docs: README overview of repo layout", {}),
            (9, 4, "terraform: analysts group read access to mart", {}),
        ]
        for days_ago, eng, msg, files in hist:
            self.w.commits.append(Commit(self.t_start - timedelta(days=days_ago, hours=self.rng.uniform(1, 8)),
                                         ENGINEERS[eng], msg, files))
        # benign in-window commits (noise / red herrings)
        f = self.w.repo_file("README.md") or ""
        self.w.commits.append(Commit(self.t_start + timedelta(hours=7.3), ENGINEERS[2],
                                     "docs: add on-call escalation section", {"README.md": f + "\n## On-call\nPage #data-oncall via PagerDuty.\n"}))
        tf = self.w.repo_file("terraform/storage.tf") or ""
        self.w.commits.append(Commit(self.t_start + timedelta(hours=30.6), ENGINEERS[4],
                                     "terraform: extend logs archive retention to 400d",
                                     {"terraform/storage.tf": tf.replace("age = 365", "age = 400")}))

    # ============================================================== workload
    def build_orders(self) -> None:
        t = self.t_start - timedelta(days=5)
        n = 0
        while t < self.t_end:
            hour = t.hour + t.minute / 60
            rate = 3.0 + 2.0 * math.sin((hour - 9) / 24 * 2 * math.pi)  # per 5 min
            for _ in range(self._poisson(rate)):
                n += 1
                created = t + timedelta(seconds=self.rng.uniform(0, 300))
                sl = self.rng.choices(list(SERVICE_LEVELS), weights=[2, 3, 5])[0]
                o = Order(
                    order_id=f"ORD-{700000 + n}",
                    tracking_id=f"NW{9100000000 + n * 7}",
                    created=created,
                    service_level=sl,
                    promised=created + timedelta(hours=SERVICE_LEVELS[sl]),
                    email=f"customer{n}@mail.example.com",
                    phone=f"+1-555-{self.rng.randint(100, 999)}-{self.rng.randint(1000, 9999)}",
                    origin=self.rng.choice(COUNTRIES), dest=self.rng.choice(COUNTRIES),
                )
                fac = self.rng.sample(list(FACILITIES), 3)
                ts = created + timedelta(hours=self.rng.uniform(0.5, 2.5))
                o.events.append((ts, "PICKED_UP", fac[0]))
                ts += timedelta(hours=self.rng.uniform(3, 10))
                o.events.append((ts, "IN_TRANSIT", fac[1]))
                ts += timedelta(hours=self.rng.uniform(8, SERVICE_LEVELS[sl] * 0.6))
                o.events.append((ts, "OUT_FOR_DELIVERY", fac[2]))
                ts += timedelta(hours=self.rng.uniform(1, 8))
                o.events.append((ts, "EXCEPTION" if self.rng.random() < 0.04 else "DELIVERED", fac[2]))
                o.events = [e for e in o.events if e[0] <= self.t_end]
                self.orders.append(o)
            t += STEP

    def _poisson(self, lam: float) -> int:
        l, k, p = math.exp(-lam), 0, 1.0
        while True:
            p *= self.rng.random()
            if p <= l:
                return k
            k += 1

    # ============================================================ main loop
    def run(self) -> World:
        self.build_catalog()
        self.build_repo()
        for hook in self.pre_hooks:
            hook(self)
        self.build_orders()
        self._pre_window_state()

        all_events = sorted(
            ((ts, o, et, fac, f"evt-{o.tracking_id[-6:]}-{i}") for o in self.orders for i, (ts, et, fac) in enumerate(o.events)),
            key=lambda e: e[0],
        )
        api_pending: list = [e for e in all_events if e[0] >= self.t_start]
        api_idx = 0
        backlog: list[tuple] = []  # published, not yet consumed by Dataflow: (event, publish_time, dup)
        pending_orders = sorted((o for o in self.orders if o.created >= self.t_start), key=lambda o: o.created)
        order_idx = 0
        cdc_queue: list[Order] = []
        last_cdc_landed = self.t_start
        workers = 3
        # tick on whole 5-minute marks: schedules are matched by minute, so an offset clock would never run the hourly DAG
        t = self.t_start.replace(second=0, microsecond=0)
        t += timedelta(minutes=-t.minute % 5)
        while t < self.t_end:
            fx = self.fx
            # ---------------------------------------------------- orders CDC
            while order_idx < len(pending_orders) and pending_orders[order_idx].created < t + STEP:
                cdc_queue.append(pending_orders[order_idx])
                order_idx += 1
            if fx.cdc_stalled(t):
                if t.minute % 15 == 0:
                    self._log(t, "ERROR", "datastream/orders-cdc",
                              f"Stream orders-cdc is RUNNING with errors; no events read from source in the last 15 min: {fx.cdc_error(t)}",
                              stream="orders-cdc")
            else:
                for o in cdc_queue:
                    self.landed_orders[o.order_id] = max(o.created, t) + timedelta(seconds=self.rng.uniform(20, 90))
                    last_cdc_landed = max(last_cdc_landed, o.created)
                cdc_queue = []
            self.w.series("datastream.googleapis.com/stream/freshness_seconds", "datastream/orders-cdc").append(
                (t, max(30.0, (t - last_cdc_landed).total_seconds()) if not fx.cdc_stalled(t) else (t - last_cdc_landed).total_seconds()))

            # ---------------------------------------------- scan-ingestor poll
            status = fx.api_status(t)
            available = []
            while api_idx < len(api_pending) and api_pending[api_idx][0] < t:
                available.append(api_pending[api_idx])
                api_idx += 1
            fetched: list = []
            if status == 200:
                k = min(len(available), fx.api_fetch_cap(t))
                fetched, not_fetched = available[:k], available[k:]
                if not_fetched:  # put back at the head of the cursor
                    api_pending[api_idx - len(not_fetched):api_idx] = not_fetched
                    api_idx -= len(not_fetched)
            else:
                api_pending[api_idx - len(available):api_idx] = available
                api_idx -= len(available)
            ok_calls = 4 if status == 200 else 0
            err_calls = 0 if status == 200 else 4
            limited = 0
            if status == 200 and fx.api_fetch_cap(t) < 10**9:
                limited = self.rng.randint(8, 14)
            code_series = {"2xx": ok_calls + (4 if limited else 0), "4xx": (err_calls if 400 <= status < 500 else 0) + limited,
                           "5xx": err_calls if status >= 500 else 0}
            gap = fx.logging_gap(t)  # these are log-based metrics: a log-sink outage drops them too
            if not gap:
                for cls, v in code_series.items():
                    self.w.series("logging.googleapis.com/user/ingestor_upstream_responses",
                                  f"cloudrun/scan-ingestor;code_class={cls}").append((t, float(v)))
            lag = (t - api_pending[api_idx][0]).total_seconds() if api_idx < len(api_pending) and api_pending[api_idx][0] < t else 0.0
            if not gap:
                self.w.series("logging.googleapis.com/user/ingestor_cursor_lag_seconds", "cloudrun/scan-ingestor").append((t, lag))
            if status != 200:
                self._log(t, "ERROR", "cloudrun/scan-ingestor",
                          f"GET https://api.trackhub.example.com/v3/events failed: HTTP {status} {fx.api_error_detail(t)}",
                          revision=self._ingestor_revision(t))
            elif limited:
                self._log(t, "WARNING", "cloudrun/scan-ingestor",
                          f"GET https://api.trackhub.example.com/v3/events returned HTTP 429 Too Many Requests for {limited} of "
                          f"{limited + 4} page requests ({fx.api_error_detail(t)}); retrying next cycle",
                          revision=self._ingestor_revision(t))
            elif t.minute % 30 == 0:
                self._log(t, "INFO", "cloudrun/scan-ingestor", f"Poll complete: fetched={len(fetched)} published={len(fetched)} cursor_lag_s=0",
                          revision=self._ingestor_revision(t))

            published = []
            for e in fetched:
                published.append((e, t, False))
                if self.rng.random() < fx.dup_fraction(t):
                    published.append((e, t, True))
            if fx.ts_shift_bug(t) and t.minute == 0 and fetched:
                e = fetched[0]
                off = FACILITIES[e[3]]
                local = e[0] + timedelta(hours=off)
                sign = "+" if off >= 0 else "-"
                hh, mm = int(abs(off)), int(round((abs(off) % 1) * 60))
                self._log(t, "DEBUG", "cloudrun/scan-ingestor",
                          f"parsed event {e[4]} occurred_at={local.strftime('%Y-%m-%dT%H:%M:%S')}{sign}{hh:02d}:{mm:02d} "
                          f"-> event_ts={local.strftime('%Y-%m-%dT%H:%M:%S')}+00:00", revision=self._ingestor_revision(t))
            backlog.extend(published)
            if not gap:
                self.w.series("logging.googleapis.com/user/ingestor_events_published", "cloudrun/scan-ingestor").append(
                    (t, float(len(published))))

            # ----------------------------------------------------- Dataflow
            max_w = fx.dataflow_max_workers(t)
            demand = len(backlog)
            want = min(max_w, max(2, math.ceil(demand / 6)))
            if want != workers:
                self._log(t, "INFO", "dataflow/scan-stream",
                          f"Autoscaling: {'raised' if want > workers else 'reduced'} the number of workers to {want}"
                          + (f" (capped by max_num_workers={max_w})" if want == max_w and demand / 6 > max_w else ""), job="scan-stream")
                workers = want
            capacity = workers * 6
            consumed, backlog = backlog[:capacity], backlog[capacity:]
            rows_in = 0
            for (ev, pub_t, dup) in consumed:
                ts, o, et, fac, eid = ev
                event_ts = ts
                if fx.ts_shift_bug(pub_t):
                    event_ts = ts + timedelta(hours=FACILITIES[fac])
                ingest = t + timedelta(seconds=self.rng.uniform(5, 290))
                self.scan_rows.append((eid, o.tracking_id, et, event_ts.replace(tzinfo=None, microsecond=0), fac, ingest.replace(tzinfo=None, microsecond=0),
                                       "3.0" if not dup else "3.0-replay"))
                rows_in += 1
            oldest = (t - backlog[0][1]).total_seconds() if backlog else 0.0
            self.w.series("pubsub.googleapis.com/subscription/num_undelivered_messages", "pubsub/scan-events").append((t, float(len(backlog))))
            self.w.series("pubsub.googleapis.com/subscription/oldest_unacked_message_age", "pubsub/scan-events").append((t, oldest))
            self.w.series("dataflow.googleapis.com/job/system_lag", "dataflow/scan-stream").append(
                (t, max(oldest, self.rng.uniform(8, 25))))
            self.w.series("dataflow.googleapis.com/job/current_num_workers", "dataflow/scan-stream").append((t, float(workers)))
            self.w.series("bigquery.googleapis.com/storage/rows_inserted", "bq/raw.scan_events").append((t, float(rows_in)))
            if self.rng.random() < 0.004:
                self._log(t, "WARNING", "dataflow/scan-stream", "Hot key detected in step GroupByTrackingId; throughput may be reduced",
                          job="scan-stream")

            # --------------------------------------------------- Composer
            if t.minute == 15:
                self._run_shipment_marts(t)
            if t.hour == 2 and t.minute == 0:
                self._run_manifest_load(t)
            if t.minute == 0 and t.hour % 4 == 0:
                self._log(t, "INFO", "composer/shipment_marts", "Scheduler heartbeat OK; 0 zombie tasks; pool default_pool 3/32 slots used")

            # ---------------------------------------------------- eta-api
            # a run is simulated in one go when it is scheduled, so only count what had finished by t
            built = max((b[0] for b in self.fct_builds if b[0] <= t), default=None)
            fresh_fct = (t - built).total_seconds() / 60 if built else 0
            self.w.series("run.googleapis.com/request_latencies_p95", "cloudrun/eta-api").append(
                (t, self.rng.uniform(180, 320) * (1.0 + (0.4 if self.fx.bq_transient_error_rate(t) > 0 else 0))))
            self.w.series("custom.googleapis.com/table/freshness_minutes", "bq/mart.fct_shipments").append((t, fresh_fct))
            last_kpi = max((r[5] for r in self.kpi_rows if r[5] <= t.replace(tzinfo=None)), default=None)
            self.w.series("custom.googleapis.com/table/freshness_minutes", "bq/mart.delivery_kpis").append(
                (t, max(0.0, (t.replace(tzinfo=None, microsecond=0) - last_kpi).total_seconds() / 60) if last_kpi else 0.0))
            newest_scan = max((r[5] for r in self.scan_rows[-500:]), default=None)
            self.w.series("custom.googleapis.com/table/freshness_minutes", "bq/raw.scan_events").append(
                (t, max(0.0, (t.replace(tzinfo=None, microsecond=0) - newest_scan).total_seconds() / 60) if newest_scan else 0.0))
            self.w.series("bigquery.googleapis.com/reservation/slots_capacity", "bq-reservation/prod-batch").append(
                (t, float(fx.reservation_slots(t))))
            self.w.series("custom.googleapis.com/table/dlq_rows", "bq/raw.scan_events_dlq").append((t, 0.0))
            t += STEP

        self._ambient_noise()
        for hook in self.post_hooks:
            hook(self)
        self._cut_at_observation_time()
        self._finalize_tables()
        return self.w

    def _cut_at_observation_time(self) -> None:
        """Remove everything the simulation computed ahead of the moment at which the platform is observed."""
        w, now = self.w, iso(self.t_end)
        w.logs = [l for l in w.logs if l["ts"] <= now]
        w.runs = [r for r in w.runs if r["start"] <= now]
        running = {r.get("bq_job_id") for r in w.runs if r["end"] > now}
        for r in w.runs:
            if r["end"] > now:
                r.update(state="running", end=None, duration_s=None)
                r.pop("error", None)
        w.jobs = [j for j in w.jobs if j["created"] <= now]
        for j in w.jobs:
            if j["job_id"] in running:
                j.update(state="RUNNING", duration_s=None, total_slot_ms=None, total_bytes_processed=None)
                j.pop("error_result", None)
        for key, pts in w.metrics.items():
            w.metrics[key] = [p for p in pts if p[0] <= self.t_end]
        cut = self.t_end.replace(tzinfo=None)
        self.kpi_rows = [r for r in self.kpi_rows if r[5] <= cut]
        self.dq_rows = [r for r in self.dq_rows if r[0] <= cut]

    # ------------------------------------------------------------ pre window
    def _pre_window_state(self) -> None:
        """Data that already existed when the observation window opened."""
        for o in self.orders:
            if o.created < self.t_start:
                self.landed_orders[o.order_id] = o.created + timedelta(seconds=self.rng.uniform(20, 90))
                for i, (ts, et, fac) in enumerate(o.events):
                    if ts < self.t_start:
                        ingest = ts + timedelta(seconds=self.rng.uniform(40, 400))
                        self.scan_rows.append((f"evt-{o.tracking_id[-6:]}-{i}", o.tracking_id, et, ts.replace(tzinfo=None, microsecond=0), fac,
                                               ingest.replace(tzinfo=None, microsecond=0), "3.0"))
        # manifests before the window
        d = (self.t_start - timedelta(days=6)).date()
        while datetime(d.year, d.month, d.day, 2, 6, tzinfo=UTC) < self.t_start:
            self._manifest_rows_for(d, datetime(d.year, d.month, d.day, 2, 6, tzinfo=UTC), self.fx.manifest_header(d))
            self._manifest_object(d)
            d += timedelta(days=1)
        # KPI / fct history before the window, computed from the same data
        h = (self.t_start - timedelta(hours=36)).replace(minute=15, second=0)
        while h < self.t_start:
            self.stg_snapshot_time = h
            self.fct_counts.append(self._fct_rowcount(h))
            shipments, delivered, on_time, transit = self._kpi_at(h)
            self.kpi_rows.append((h.replace(minute=0, tzinfo=None, microsecond=0), shipments, delivered, on_time, transit,
                                  (h + timedelta(minutes=12)).replace(tzinfo=None, microsecond=0)))
            h += timedelta(hours=1)
        self.stg_snapshot_time = None

    # ---------------------------------------------------- shipment_marts DAG
    def _run_shipment_marts(self, t: datetime) -> None:
        dag = "shipment_marts"
        run_id = f"scheduled__{iso(t.replace(minute=15))}"
        cur = t + timedelta(seconds=self.rng.uniform(5, 40))
        base = {"stg_scans": 3.5, "fct_shipments": 5.5, "agg_delivery_kpis": 2.0, "dq_checks": 1.5, "publish_kpis": 0.6}
        failed = False
        slots = self.fx.reservation_slots(t)
        for task in ["stg_scans", "fct_shipments", "agg_delivery_kpis", "dq_checks", "publish_kpis"]:
            if failed:
                self.w.runs.append({"dag_id": dag, "task_id": task, "run_id": run_id, "try_number": 0, "state": "upstream_failed",
                                    "start": iso(cur), "end": iso(cur), "duration_s": 0, "operator": "BigQueryInsertJobOperator"})
                continue
            for attempt in range(1, 4):
                factor = self.fx.task_duration_factor(dag, task, cur) * (500 / max(slots, 1)) ** 0.9
                dur = timedelta(minutes=base[task] * self.rng.uniform(0.8, 1.25) * factor)
                err = self.fx.task_error(dag, task, cur)
                transient = None
                if not err and self.rng.random() < self.fx.bq_transient_error_rate(cur):
                    transient = ("Error 503: The service is currently unavailable. reason: backendError, location: us-central1"
                                 if self.rng.random() < 0.5 else
                                 "Error 500: An internal error occurred and the request could not be completed. reason: internalError")
                timed_out = not err and not transient and dur > JOB_TIMEOUT
                if timed_out:
                    dur = JOB_TIMEOUT
                    err = ("Job execution was cancelled: Job timed out after 30 minutes. reason: timeout")
                job_id = self._bq_job(cur, dur, task, err or transient, slots, timed_out=timed_out)
                end = cur + (dur if timed_out or not (err or transient) else min(dur, timedelta(minutes=self.rng.uniform(0.2, 1.5))))
                state = "success" if not (err or transient) else ("up_for_retry" if attempt < 3 else "failed")
                rec = {"dag_id": dag, "task_id": task, "run_id": run_id, "try_number": attempt, "state": state,
                       "start": iso(cur), "end": iso(end), "duration_s": int((end - cur).total_seconds()),
                       "operator": "BigQueryInsertJobOperator", "bq_job_id": job_id}
                if err or transient:
                    rec["error"] = f"google.api_core.exceptions: {err or transient}"
                    self._log(end, "ERROR", "composer/shipment_marts",
                              f"Task {dag}.{task} (try {attempt}/3) failed: {err or transient}", run_id=run_id, task_id=task)
                self.w.runs.append(rec)
                cur = end + timedelta(seconds=self.rng.uniform(3, 20))
                if state == "success":
                    self._on_task_success(task, end, run_id)
                    break
                if state == "failed":
                    failed = True
                    break
                cur += timedelta(minutes=2)
        self.w.series("composer.googleapis.com/workflow/run_duration", "composer/shipment_marts").append(
            (cur + (t - cur) % STEP, (cur - t).total_seconds()))  # known only once the run has finished

    def _on_task_success(self, task: str, end: datetime, run_id: str) -> None:
        if task == "stg_scans":
            self.stg_snapshot_time = end
        elif task == "fct_shipments":
            self.fct_snapshot_time = end
            self.fct_lookback_at_snapshot = self.fx.fct_lookback_hours(end)
            self.fct_builds.append((end, self.stg_snapshot_time, self.fct_lookback_at_snapshot))
            self.fct_counts.append(self._fct_rowcount(end))
        elif task == "agg_delivery_kpis":
            shipments, delivered, on_time, transit = self._kpi_at(end)
            self.kpi_rows.append((end.replace(minute=0, second=0, microsecond=0, tzinfo=None), shipments, delivered, on_time, transit,
                                  end.replace(tzinfo=None, microsecond=0)))
        elif task == "dq_checks":
            self._dq(end, run_id)

    def _visible_orders(self, at: datetime) -> list[Order]:
        cut = at.replace(tzinfo=None, microsecond=0)
        return [o for o in self.orders if o.order_id in self.landed_orders and self.landed_orders[o.order_id].replace(tzinfo=None, microsecond=0) <= cut]

    def _manifest_ids(self, at: datetime) -> set[str]:
        cut = at.replace(tzinfo=None, microsecond=0)
        return {r[1] for r in self.manifest_rows if r[6] <= cut and r[2] is not None}

    def _fct_rowcount(self, at: datetime) -> int:
        orders = self._visible_orders(at)
        orders = [o for o in orders if o.created >= at - timedelta(hours=self.fx.fct_lookback_hours(at))]
        return len(orders)

    def _kpi_at(self, at: datetime) -> tuple[int, int, float, float]:
        cut = at.replace(tzinfo=None, microsecond=0)
        orders = [o for o in self._visible_orders(at) if o.created >= at - timedelta(hours=self.fct_lookback_at_snapshot)]
        stg_cut = (self.stg_snapshot_time or at).replace(tzinfo=None, microsecond=0)
        by_track: dict[str, list] = {}
        for r in self.scan_rows:
            if r[5] <= stg_cut:
                by_track.setdefault(r[1], []).append(r)
        delivered = on_time = 0
        transit = []
        for o in orders:
            rows = by_track.get(o.tracking_id, [])
            d = [r[3] for r in rows if r[2] == "DELIVERED"]
            if d:
                delivered += 1
                if min(d) <= o.promised.replace(tzinfo=None, microsecond=0):
                    on_time += 1
                first = min(r[3] for r in rows)
                transit.append((min(d) - first).total_seconds() / 3600)
        rate = round(on_time / delivered, 4) if delivered else 0.0
        return len(orders), delivered, rate, round(statistics.mean(transit), 2) if transit else 0.0

    def _dq(self, at: datetime, run_id: str) -> None:
        cut = at.replace(tzinfo=None, microsecond=0)
        recent = [r for r in self.scan_rows if cut - timedelta(hours=24) <= r[5] <= cut]
        ids = [r[0] for r in recent]
        dups = len(ids) - len(set(ids))
        future = sum(1 for r in recent if r[3] > cut + timedelta(minutes=10))
        orders = [o for o in self._visible_orders(at) if o.created >= at - timedelta(days=4)]
        intl = [o for o in orders if o.origin != o.dest and o.created < at - timedelta(hours=30)]
        mids = self._manifest_ids(at)
        null_hs = sum(1 for o in intl if o.tracking_id not in mids) / max(len(intl), 1)
        hist = self.fct_counts[-48:-1] or self.fct_counts
        med = statistics.median(hist) if hist else 0
        cnt = self.fct_counts[-1] if self.fct_counts else 0
        newest = max((r[5] for r in self.scan_rows if r[5] <= cut), default=cut)
        fresh = (cut - newest).total_seconds() / 60
        checks = [
            ("unique_event_id", "raw.scan_events", dups == 0, float(dups), 0.0),
            ("no_future_event_ts", "raw.scan_events", future == 0, float(future), 0.0),
            ("not_null_hs_code", "mart.fct_shipments", null_hs <= 0.02, round(null_hs, 4), 0.02),
            ("row_count_fct", "mart.fct_shipments", abs(cnt - med) <= 0.3 * med if med else True, float(cnt), round(med, 1)),
            ("freshness_scans", "raw.scan_events", fresh <= 30, round(fresh, 1), 30.0),
        ]
        for name, table, ok, observed, threshold in checks:
            self.dq_rows.append((cut, name, table, "PASS" if ok else "FAIL", observed, threshold, run_id))
            if not ok:
                self._log(at, "WARNING", "composer/shipment_marts",
                          f"DQ check {name} on {table} FAILED: observed={observed} threshold={threshold}", run_id=run_id, task_id="dq_checks")

    # ------------------------------------------------- partner manifest DAG
    def _manifest_object(self, d: date) -> dict | None:
        header = self.fx.manifest_header(d)
        arrival = datetime(d.year, d.month, d.day, 1, 30, tzinfo=UTC) + timedelta(minutes=self.rng.uniform(-10, 10) +
                                                                                   self.fx.manifest_arrival_delay_min(d))
        if arrival > self.t_end:
            return None
        rows = [o for o in self.orders if o.origin != o.dest and o.created.date() == d - timedelta(days=1)]
        preview = [",".join(header)]
        for o in rows[:3]:
            preview.append(f"{d.isoformat()},{o.tracking_id},{self.rng.randint(1000, 9999)}.{self.rng.randint(10, 99)},"
                           f"{self.rng.uniform(20, 900):.2f},{o.origin},{o.dest}")
        obj = {"bucket": "nw-partner-drops", "name": f"customs/manifest_{d.strftime('%Y%m%d')}.csv",
               "created": iso(arrival), "size_bytes": 64 * len(rows) + 120, "content_type": "text/csv",
               "uploader": "sftp-gateway@partner.globalcustoms.example.com", "preview_first_lines": preview}
        self.w.objects.append(obj)
        return obj

    def _manifest_rows_for(self, d: date, load_time: datetime, header: list[str]) -> None:
        idx = {h: i for i, h in enumerate(header)}
        for o in self.orders:
            if o.origin != o.dest and o.created.date() == d - timedelta(days=1):
                hs = f"{self.rng.randint(1000, 9999)}.{self.rng.randint(10, 99)}" if "hs_code" in idx else None
                self.manifest_rows.append((d, o.tracking_id, hs, round(self.rng.uniform(20, 900), 2), o.origin, o.dest,
                                           load_time.replace(tzinfo=None, microsecond=0)))

    def _run_manifest_load(self, t: datetime) -> None:
        d = t.date()
        dag, run_id = "partner_manifest_load", f"scheduled__{iso(t)}"
        obj = self._manifest_object(d)
        if obj is None:
            return
        arrival = datetime.strptime(obj["created"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        start = t + timedelta(seconds=20)
        sensor_end = max(start + timedelta(seconds=30), arrival + timedelta(minutes=1))
        self.w.runs.append({"dag_id": dag, "task_id": "wait_for_manifest", "run_id": run_id, "try_number": 1, "state": "success",
                            "start": iso(start), "end": iso(sensor_end), "duration_s": int((sensor_end - start).total_seconds()),
                            "operator": "GCSObjectExistenceSensor"})
        load_start = sensor_end + timedelta(seconds=10)
        if self.fx.manifest_deleted_before_load(d):
            obj["deleted"] = iso(load_start - timedelta(seconds=4))
            obj["deleted_by"] = "GCS Object Lifecycle Management"
        header = self.fx.manifest_header(d)
        expected = ["manifest_date", "tracking_id", "hs_code", "declared_value_usd", "origin_country", "dest_country"]
        err = None
        deleted = obj.get("deleted")
        if deleted and datetime.strptime(deleted, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC) < load_start:
            err = (f"404 Not found: URI gs://nw-partner-drops/{obj['name']} (reason: notFound). "
                   "Error while reading data, error message: Not found")
        elif header != expected:
            bad = [h for h in header if h not in expected]
            err = ("400 Error while reading data, error message: CSV table references column position 2, but line starting at "
                   f"position:0 contains a header field '{bad[0] if bad else header[2]}' that does not match the provided schema field "
                   "'hs_code'. Provided Schema does not match Table nw-data-prod:raw.customs_manifest.")
        dur = timedelta(minutes=self.rng.uniform(1.0, 2.5))
        tries = 1 if not err else 3
        cur = load_start
        for attempt in range(1, tries + 1):
            job_id = self._bq_job(cur, dur, "load_manifest", err, 500, kind="LOAD",
                                  destination="raw.customs_manifest", source=f"gs://nw-partner-drops/{obj['name']}")
            end = cur + (dur if not err else timedelta(seconds=self.rng.uniform(8, 25)))
            state = "success" if not err else ("up_for_retry" if attempt < tries else "failed")
            rec = {"dag_id": dag, "task_id": "load_manifest", "run_id": run_id, "try_number": attempt, "state": state,
                   "start": iso(cur), "end": iso(end), "duration_s": int((end - cur).total_seconds()),
                   "operator": "GCSToBigQueryOperator", "bq_job_id": job_id}
            if err:
                rec["error"] = f"google.api_core.exceptions.BadRequest: {err}"
                self._log(end, "ERROR", "composer/partner_manifest_load", f"Task {dag}.load_manifest (try {attempt}/{tries}) failed: {err}",
                          run_id=run_id, task_id="load_manifest")
            self.w.runs.append(rec)
            cur = end + timedelta(minutes=5)
        if not err:
            self._manifest_rows_for(d, load_start + dur, header)
            self._log(load_start + dur, "INFO", "composer/partner_manifest_load",
                      f"Loaded gs://nw-partner-drops/{obj['name']} into raw.customs_manifest", run_id=run_id)

    # --------------------------------------------------------------- BQ jobs
    def _bq_job(self, created: datetime, dur: timedelta, label: str, err: str | None, slots: int, kind: str = "QUERY",
                destination: str | None = None, source: str | None = None, principal: str = "sa-composer@nw-data-prod.iam.gserviceaccount.com",
                timed_out: bool = False) -> str:
        self._job_seq += 1
        ran = timed_out or not err  # a job that hits the timeout has used slots until then
        job_id = f"bqjob_{created.strftime('%Y%m%d%H%M')}_{self._job_seq:05d}"
        dest = destination or {"stg_scans": "staging.stg_scans", "fct_shipments": "mart.fct_shipments",
                               "agg_delivery_kpis": "mart.delivery_kpis", "dq_checks": "ops.dq_results",
                               "publish_kpis": "mart.delivery_kpis_latest"}.get(label)
        rec = {"job_id": job_id, "created": iso(created), "job_type": kind, "principal": principal, "label": label,
               "destination": dest, "state": "DONE", "location": "us-central1", "reservation": "prod-batch",
               "duration_s": int(dur.total_seconds()) if ran else None,
               "total_slot_ms": int(dur.total_seconds() * 1000 * min(slots, 400) * self.rng.uniform(0.2, 0.5)) if ran else 0,
               "total_bytes_processed": int(self.rng.uniform(0.5, 4) * 1e9) if kind == "QUERY" and not err else 0}
        if source:
            rec["source_uris"] = [source]
        if err:
            rec["error_result"] = err
        self.w.jobs.append(rec)
        return job_id

    # ---------------------------------------------------------------- noise
    def _ingestor_revision(self, t: datetime) -> str:
        revs = sorted((c for c in self.w.changes if c["component"] == "cloudrun/scan-ingestor" and c["kind"] == "deploy"),
                      key=lambda c: c["ts"])
        rev = "scan-ingestor-00041-kav"
        for c in revs:
            if c["ts"] <= iso(t):
                rev = c["details"].get("revision", rev)
        return rev

    def _log(self, ts: datetime, sev: str, comp: str, msg: str, **labels) -> None:
        if self.fx.logging_gap(ts):
            return
        self.w.log(ts, sev, comp, msg, **labels)

    def _ambient_noise(self) -> None:
        w, r = self.w, self.rng
        s = self.t_start
        # analyst ad-hoc queries
        t = s
        while t < self.t_end:
            if 8 <= t.hour <= 22 and r.random() < 0.15:
                self._bq_job(t, timedelta(seconds=r.uniform(3, 90)), "adhoc", None, 500,
                             principal=r.choice(["analyst.one@northwind.example.com", "bi-looker@nw-data-prod.iam.gserviceaccount.com"]))
            t += timedelta(minutes=20)
        # unrelated changes (red herrings)
        w.change(s + timedelta(hours=7.4), "commit_merged", "repo/data-platform", ENGINEERS[2], "docs: add on-call escalation section")
        w.change(s + timedelta(hours=30.7), "terraform_apply", "gcs/nw-logs-archive", TF_BOT,
                 "Apply: google_storage_bucket.logs_archive lifecycle age 365 -> 400", plan="1 to change, 0 to add, 0 to destroy")
        w.change(self.t_end - timedelta(hours=r.uniform(2.5, 5)), "deploy", "cloudrun/eta-api", "cloudbuild@nw-data-prod",
                 "Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)", revision="eta-api-00213-qox",
                 image="us-docker.pkg.dev/nw-data-prod/apps/eta-api:7c1e9a2")
        w.change(s + timedelta(hours=50.2), "secret_version_added", "secret/looker-db-password", "secret-rotator@nw-data-prod.iam.gserviceaccount.com",
                 "Rotated secret looker-db-password: version 12 enabled, version 11 scheduled for destruction in 7d")
        w.change(s + timedelta(hours=18.9), "dashboard_edit", "looker/ontime-dashboard", "analyst.one@northwind.example.com",
                 "Edited tile 'On-time % by service level' (changed colour palette)")
        w.change(s + timedelta(hours=61.0), "iam_policy_change", "bq/mart", TF_BOT,
                 "Added roles/bigquery.dataViewer for group:finance-analytics@northwind.example.com on dataset mart")
        for i in range(r.randint(3, 6)):
            t = s + timedelta(minutes=r.uniform(0, (self.t_end - s).total_seconds() / 60))
            self._log(t, "WARNING", "cloudrun/eta-api", "Slow BigQuery read for /v1/eta (1420ms); serving cached result",
                      route="/v1/eta")
        for i in range(r.randint(2, 4)):
            t = s + timedelta(minutes=r.uniform(0, (self.t_end - s).total_seconds() / 60))
            self._log(t, "WARNING", "cloudrun/scan-ingestor",
                      "Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)")
        # GCP status history: resolved, unrelated
        w.health.append({"start": iso(s + timedelta(hours=11)), "end": iso(s + timedelta(hours=12.5)), "service": "Cloud Logging",
                         "provider": "Google Cloud", "region": "europe-west1", "status": "RESOLVED",
                         "title": "Delays in log ingestion in europe-west1",
                         "updates": ["Mitigated: log ingestion delays in europe-west1 have recovered."]})
        w.health.append({"start": iso(s + timedelta(hours=40)), "end": iso(s + timedelta(hours=40.6)), "service": "TrackHub API",
                         "provider": "TrackHub status page", "region": "global", "status": "RESOLVED",
                         "title": "Elevated latency on /v3/labels endpoint",
                         "updates": ["Label generation latency back to normal. Events API was not affected."]})
        # tickets: past incidents and runbooks (contain PII / a leaked secret to exercise masking)
        tk = [
            ("INC-2291", "incident", -26, "Dataflow scan-stream lag due to hot key on bulk returns",
             "Postmortem: a bulk-return batch produced a hot key in GroupByTrackingId. Lag peaked at 45 min. "
             "Fix: added key salting. Contact: Mei Chen, mei.chen@northwind.example.com, +1-555-201-3344.", ["dataflow/scan-stream"]),
            ("INC-2304", "incident", -19, "partner_manifest_load late: partner SFTP outage",
             "Partner SFTP gateway was down; manifest arrived at 05:10Z. No code change needed. Partner contact ops@globalcustoms.example.com.",
             ["composer/partner_manifest_load", "gcs/nw-partner-drops"]),
            ("INC-2317", "incident", -12, "BigQuery 'quotaExceeded' on analyst ad-hoc queries",
             "Analyst ran unbounded cross join. Mitigated by per-user custom quota. Not related to batch reservation.", ["bq-reservation/prod-batch"]),
            ("INC-2330", "incident", -6, "TrackHub API returned 503 for 40 minutes (vendor outage)",
             "Vendor-side outage confirmed on status.trackhub.example.com. Ingestor caught up automatically via cursor. "
             "Debug note from on-call: tested with header Authorization: Bearer th_live_9f8e7d6c5b4a39281706f5e4d3c2b1a0 (rotate!)",
             ["ext/trackhub-api", "cloudrun/scan-ingestor"]),
            ("RB-101", "runbook", -60, "Runbook: shipment_marts DAG failures",
             "1) Check task logs in Composer. 2) Check BigQuery job error_result. 3) Check recent merges to sql/ and terraform/iam.tf. "
             "4) Check reservation prod-batch utilisation. Escalation: #data-oncall.", ["composer/shipment_marts"]),
            ("RB-102", "runbook", -60, "Runbook: scan-ingestor not publishing",
             "Check upstream_responses metric by code class. 401/403 => credentials (Secret Manager version pinned in config/ingestor.yaml). "
             "429 => vendor rate limit (contract: 10 req/min). 5xx => vendor outage, check TrackHub status page.", ["cloudrun/scan-ingestor"]),
            ("RB-103", "runbook", -60, "Runbook: orders CDC (Datastream) lag",
             "Check datastream freshness metric and Cloud SQL operations (maintenance, failover). Stream may need resume after DB restart.",
             ["datastream/orders-cdc"]),
        ]
        for tid, typ, days, title, body, comps in tk:
            w.tickets.append({"id": tid, "type": typ, "created": iso(s + timedelta(days=days)), "status": "closed" if typ == "incident" else "active",
                              "title": title, "body": body, "components": comps})

    # ------------------------------------------------------------ warehouse
    def _finalize_tables(self) -> None:
        w = self.w
        w.tables["raw.scan_events"] = Table(
            [("event_id", "VARCHAR"), ("tracking_id", "VARCHAR"), ("event_type", "VARCHAR"), ("event_ts", "TIMESTAMP"),
             ("facility", "VARCHAR"), ("ingest_ts", "TIMESTAMP"), ("payload_version", "VARCHAR")], self.scan_rows)
        w.tables["raw.scan_events_dlq"] = Table([("ingest_ts", "TIMESTAMP"), ("error", "VARCHAR"), ("raw_payload", "VARCHAR")], self.dlq_rows)
        orders = []
        for o in self.orders:
            if o.order_id in self.landed_orders:
                cdc = self.landed_orders[o.order_id].replace(tzinfo=None, microsecond=0)
                orders.append((o.order_id, o.tracking_id, o.email, o.phone, o.service_level, o.promised.replace(tzinfo=None, microsecond=0),
                               o.created.replace(tzinfo=None, microsecond=0), o.origin, o.dest, cdc))
        w.tables["raw.orders"] = Table(
            [("order_id", "VARCHAR"), ("tracking_id", "VARCHAR"), ("customer_email", "VARCHAR"), ("customer_phone", "VARCHAR"),
             ("service_level", "VARCHAR"), ("promised_delivery_ts", "TIMESTAMP"), ("created_ts", "TIMESTAMP"),
             ("origin_country", "VARCHAR"), ("dest_country", "VARCHAR"), ("_cdc_ts", "TIMESTAMP")], orders)
        w.tables["raw.customs_manifest"] = Table(
            [("manifest_date", "DATE"), ("tracking_id", "VARCHAR"), ("hs_code", "VARCHAR"), ("declared_value_usd", "DOUBLE"),
             ("origin_country", "VARCHAR"), ("dest_country", "VARCHAR"), ("_load_ts", "TIMESTAMP")], self.manifest_rows)
        # fct_shipments as of last successful run
        snap, stg, lookback = max((b for b in self.fct_builds if b[0] <= self.t_end), key=lambda b: b[0],
                                  default=(self.t_start, None, self.fct_lookback_at_snapshot))
        stg_cut = (stg or snap).replace(tzinfo=None, microsecond=0)
        by_track: dict[str, list] = {}
        for r in self.scan_rows:
            if r[5] <= stg_cut:
                by_track.setdefault(r[1], []).append(r)
        mids = {r[1]: r[2] for r in self.manifest_rows if r[6] <= snap.replace(tzinfo=None, microsecond=0)}
        fct = []
        for o in self._visible_orders(snap):
            if o.created < snap - timedelta(hours=lookback):
                continue
            rows = sorted(by_track.get(o.tracking_id, []), key=lambda r: r[3])
            d = [r[3] for r in rows if r[2] == "DELIVERED"]
            fct.append((o.tracking_id, o.order_id, o.service_level, rows[0][3] if rows else None, rows[-1][3] if rows else None,
                        rows[-1][2] if rows else None, d[0] if d else None, o.promised.replace(tzinfo=None, microsecond=0),
                        bool(d and d[0] <= o.promised.replace(tzinfo=None, microsecond=0)), mids.get(o.tracking_id), snap.replace(tzinfo=None, microsecond=0)))
        w.tables["mart.fct_shipments"] = Table(
            [("tracking_id", "VARCHAR"), ("order_id", "VARCHAR"), ("service_level", "VARCHAR"), ("first_scan_ts", "TIMESTAMP"),
             ("last_scan_ts", "TIMESTAMP"), ("last_event_type", "VARCHAR"), ("delivered_ts", "TIMESTAMP"),
             ("promised_delivery_ts", "TIMESTAMP"), ("on_time", "BOOLEAN"), ("hs_code", "VARCHAR"), ("updated_at", "TIMESTAMP")], fct)
        w.tables["mart.delivery_kpis"] = Table(
            [("kpi_hour", "TIMESTAMP"), ("shipments", "BIGINT"), ("delivered", "BIGINT"), ("on_time_rate", "DOUBLE"),
             ("avg_transit_hours", "DOUBLE"), ("computed_at", "TIMESTAMP")], self.kpi_rows)
        w.tables["ops.dq_results"] = Table(
            [("run_ts", "TIMESTAMP"), ("check_name", "VARCHAR"), ("table_name", "VARCHAR"), ("status", "VARCHAR"),
             ("observed", "DOUBLE"), ("threshold", "DOUBLE"), ("dag_run_id", "VARCHAR")], self.dq_rows)
        w.schema_history.append({"ts": iso(self.t_start - timedelta(days=20)), "table": "raw.scan_events", "change": "ADD COLUMN",
                                 "column": "payload_version STRING", "actor": "terraform-ci@nw-data-prod.iam.gserviceaccount.com"})
