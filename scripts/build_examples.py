"""Build three of the hand-written example bundles. Stories, tickets, code and key log lines are written by hand; loops fill in the rest.

Usage: python scripts/build_examples.py examples <temporary folder for the git repositories>
"""
import csv, json, os, random, shutil, subprocess, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
OUT = Path(sys.argv[1]); TMP = Path(sys.argv[2])
iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
T = lambda s: datetime.fromisoformat(s).replace(tzinfo=timezone.utc)

def jl(p, rows): p.write_text("".join(json.dumps(r) + "\n" for r in rows))

def bundle(name, alert, manifest, catalog, logs, metrics, runs, changes, health, tickets, tables, commits, alerts=()):
    d = OUT / name
    shutil.rmtree(d, ignore_errors=True); (d / "warehouse").mkdir(parents=True)
    (d / "alert.json").write_text(json.dumps(alert, indent=1) + "\n")
    (d / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    (d / "catalog.yaml").write_text(catalog.lstrip("\n"))
    repo = TMP / name; shutil.rmtree(repo, ignore_errors=True); repo.mkdir(parents=True)
    git = lambda *a, **k: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True, **k).stdout
    git("init", "-q", "-b", "main"); hashes = {}
    for key, ts, who, msg, files in commits:
        for path, text in files.items():
            (repo / path).parent.mkdir(parents=True, exist_ok=True); (repo / path).write_text(text)
        git("add", "-A"); mail = who.lower().replace(" ", ".") + "@" + manifest["platform"].split()[0].lower() + ".example.com"
        env = {**os.environ, "GIT_AUTHOR_NAME": who, "GIT_AUTHOR_EMAIL": mail, "GIT_COMMITTER_NAME": who, "GIT_COMMITTER_EMAIL": mail,
               "GIT_AUTHOR_DATE": iso(T(ts)), "GIT_COMMITTER_DATE": iso(T(ts))}
        git("commit", "-qm", msg, env=env); hashes[key] = git("rev-parse", "--short=12", "HEAD").strip()
        if key.startswith("m"):
            changes.append({"ts": iso(T(ts)), "kind": "commit_merged", "component": "repo/" + manifest["platform"].split()[0].lower(),
                            "actor": who, "summary": msg.split("\n")[0], "details": {"commit": hashes[key]}})
    git("bundle", "create", str(d / "repo.bundle"), "HEAD", "main")
    jl(d / "logs.jsonl", sorted(logs, key=lambda r: r["ts"])); jl(d / "runs.jsonl", sorted(runs, key=lambda r: r["start"]))
    jl(d / "changes.jsonl", sorted(changes, key=lambda r: r["ts"])); jl(d / "service_health.jsonl", health); jl(d / "tickets.jsonl", tickets)
    if alerts: jl(d / "alerts.jsonl", alerts)
    with open(d / "metrics.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["ts", "metric", "resource", "value"]); w.writerows(metrics)
    for t, rows in tables.items():
        with open(d / "warehouse" / f"{t}.csv", "w", newline="") as f: csv.writer(f, lineterminator="\n").writerows(rows)

log = lambda t, sev, comp, msg: {"ts": iso(t), "severity": sev, "component": comp, "message": msg}
def run(dag, task, start, dur, state, tryn=1, err=None):
    r = {"dag_id": dag, "task_id": task, "run_id": "scheduled__" + iso(start.replace(minute=0, second=0)), "try_number": tryn, "state": state,
         "start": iso(start), "end": iso(start + timedelta(seconds=dur)), "duration_s": dur}
    return {**r, "error": err} if err else r

# ============================================================ 1. expired root certificate, no change on our side
rng = random.Random(41); logs, metrics, runs, reads = [], [], [], [["read_hour", "region", "meters_reporting", "kwh", "loaded_at"]]
start, end, bad = T("2026-12-17T00:00"), T("2026-12-20T09:40"), T("2026-12-20T06:00")
ERR = ("SSLError: HTTPSConnectionPool(host='headend.grid.meridian.internal', port=8443): Max retries exceeded with url: /v2/reads (Caused by "
       "SSLError(SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate')))")
t = start; last = t
while t <= end:
    h = t + timedelta(minutes=5)
    if h <= end:
        if t < bad:
            logs += [log(h, "INFO", "dataproc/meter-reads-pull", f"GET /v2/reads hour={iso(t - timedelta(hours=1))} -> 200, 3 regions"),
                     log(h + timedelta(minutes=2), "INFO", "dataproc/meter-reads-pull", "Wrote 3 rows to raw.meter_reads")]
            runs.append(run("meter_hourly", "pull_reads", h, 140, "success")); runs.append(run("meter_hourly", "build_load_curve", h + timedelta(minutes=4), 75, "success"))
            for reg, n in (("north", 41200), ("south", 38750), ("west", 22900)):
                m = n - rng.randint(20, 160); reads.append([iso(t - timedelta(hours=1)), reg, m, round(m * rng.uniform(.52, .97), 1), iso(h + timedelta(minutes=2))])
        else:
            for k in range(3):
                s = h + timedelta(minutes=6 * k); st = "failed" if k == 2 else "up_for_retry"
                logs.append(log(s + timedelta(seconds=21), "ERROR", "dataproc/meter-reads-pull", f"pull_reads (try {k + 1}/3): {ERR}"))
                runs.append(run("meter_hourly", "pull_reads", s, 24, st, k + 1, ERR[:230]))
            runs.append(run("meter_hourly", "build_load_curve", h + timedelta(minutes=13), 0, "upstream_failed"))
    t += timedelta(hours=1)
t = start
while t <= end:
    if t.minute == 7 or t == start: pass
    if t < bad + timedelta(minutes=7): last = t.replace(minute=7) if t.minute >= 7 else t.replace(minute=7) - timedelta(hours=1)
    metrics.append([iso(t), "custom.googleapis.com/table/freshness_minutes", "bq/raw.meter_reads", round((t - last).total_seconds() / 60, 1)])
    metrics.append([iso(t), "custom.googleapis.com/headend/requests_ok", "onprem/meter-headend", 3 + rng.randint(38, 44)])
    t += timedelta(minutes=10)
logs += [log(T("2026-12-20T05:58"), "NOTICE", "onprem/meter-headend", "TLS listener reloaded: serving certificate issued by 'Meridian Internal Issuing CA 2026', chain root 'Meridian Internal Root 2026'"),
         log(T("2026-12-20T06:12"), "INFO", "onprem/meter-headend", "billing-gateway connected (TLSv1.3, client trust: Meridian Internal Root 2026)"),
         log(T("2026-12-20T07:12"), "INFO", "onprem/meter-headend", "billing-gateway connected (TLSv1.3, client trust: Meridian Internal Root 2026)"),
         log(T("2026-12-19T15:31"), "WARNING", "dataproc/meter-reads-pull", "Executor memory 71% of limit (job completed normally)")]
SETTINGS = """# meter-reads-pull job settings
headend:
  base_url: https://headend.grid.meridian.internal:8443
  path: /v2/reads
  timeout_s: 30
  ca_bundle: certs/meridian-root-2016.pem
spark:
  executor_memory: 4g
  executor_instances: 4
destination: raw.meter_reads
"""
PULL = '''"""Hourly pull of smart-meter reads from the on-premises head-end."""
import requests
import yaml

CFG = yaml.safe_load(open("config/meter_reads.yaml"))


def fetch(hour: str) -> list[dict]:
    head = CFG["headend"]
    r = requests.get(head["base_url"] + head["path"], params={"hour": hour}, timeout=head["timeout_s"], verify=head["ca_bundle"])
    r.raise_for_status()
    return r.json()["regions"]
'''
cert = lambda n, y, z: f"# subject: CN=Meridian Internal Root {n}\n# not before: {y}\n# not after:  {z}\n# (certificate body removed from this export)\n"
bundle("meridian-meter-reads",
  {"alert_id": "MTR-1220-0650", "source": "Cloud Monitoring", "policy": "raw.meter_reads freshness above 90 minutes", "fired_at": "2026-12-20T06:50:00Z", "resource": "bq/raw.meter_reads",
   "metric": "custom.googleapis.com/table/freshness_minutes", "condition": "value > 90 for 10 minutes", "observed_value": 103.0,
   "description": "No new meter reads. The day-ahead load forecast is built from this table at 11:00Z."},
  {"platform": "Meridian Energy metering platform", "observation_window": {"start": iso(start), "end": iso(end)}, "format_version": 1}, """
platform: meridian-metering
gcp_project: mer-meter-prod
region: europe-west1
tiers: {1: 'grid operations and market bids', 2: 'analytics, business hours'}
slas:
  bq/raw.meter_reads: 'each hour loaded within 90 minutes'
  bq/ops.load_forecast: 'built 11:00Z for the 12:00Z market bid'
components:
- {id: onprem/meter-headend, type: on_prem_service, tier: 1, owner: grid-it, description: 'Meter head-end REST service in the Leuven data centre', upstream: []}
- {id: dataproc/meter-reads-pull, type: dataproc_job, tier: 1, owner: metering-data, description: 'Hourly pull of reads over private TLS', upstream: [onprem/meter-headend], code: 'jobs/meter_reads/, config/meter_reads.yaml, certs/'}
- {id: bq/raw.meter_reads, type: bigquery_table, tier: 1, owner: metering-data, description: 'Hourly reads by region', upstream: [dataproc/meter-reads-pull]}
- {id: bq/ops.load_forecast, type: bigquery_table, tier: 1, owner: grid-analytics, description: 'Day-ahead load forecast, 11:00Z', upstream: [bq/raw.meter_reads]}
- {id: app/market-bidding, type: application, tier: 1, owner: trading, description: 'Submits the day-ahead bid at 12:00Z', upstream: [bq/ops.load_forecast]}
- {id: app/billing-gateway, type: application, tier: 2, owner: billing-it, description: 'Also reads from the head-end', upstream: [onprem/meter-headend]}
""", logs, metrics, runs,
  [{"ts": "2026-12-20T05:58:00Z", "kind": "certificate_rotation", "component": "onprem/meter-headend", "actor": "grid-it-automation", "summary": "Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026", "details": {"ticket": "PKI-311"}},
   {"ts": "2026-12-19T15:20:00Z", "kind": "deploy", "component": "dataproc/meter-reads-pull", "actor": "ci-deployer", "summary": "Deployed meter-reads-pull 1.18 (executor memory setting)", "details": {}}],
  [{"start": "2026-12-20T05:30:00Z", "end": "2026-12-20T08:10:00Z", "service": "Cloud Interconnect", "provider": "Google Cloud", "region": "europe-west4", "status": "RESOLVED", "title": "Packet loss on Interconnect attachments in europe-west4", "updates": ["Only attachments in europe-west4 were affected."]}],
  [{"id": "PKI-311", "type": "change", "created": "2026-11-24T10:00:00Z", "status": "done", "title": "Internal PKI: move to Meridian Internal Root 2026", "body": "The 2016 root expires 2027-01-15. Server certificates move to the 2026 root between 12-15 and 12-22. Clients that pin the old root must add certs/meridian-root-2026.pem before their server is moved. Head-end is scheduled for 2026-12-20 05:58Z. Confirmed ready: billing-gateway. No reply yet: metering-data.", "components": ["onprem/meter-headend", "dataproc/meter-reads-pull", "app/billing-gateway"]},
   {"id": "INC-204", "type": "postmortem", "created": "2026-06-03T09:00:00Z", "status": "closed", "title": "Meter reads stale: head-end overloaded", "body": "The head-end returned 503 during a firmware push. Fix: the pull was repeated for the missing hours; the head-end keeps 7 days of reads.", "components": ["onprem/meter-headend", "bq/raw.meter_reads"]},
   {"id": "RB-7", "type": "runbook", "created": "2026-08-10T09:00:00Z", "status": "active", "title": "Runbook: stale raw.meter_reads", "body": "1) Is the head-end up? 2) Is pull_reads failing, and with which error? 3) After the fix, clear pull_reads for each missing hour, oldest first; the load appends, so check for the hour first. Never turn off TLS verification: security policy SP-12.", "components": ["dataproc/meter-reads-pull"]}],
  {"raw.meter_reads": reads},
  [("a", "2026-05-04T09:00", "Ines Claes", "meter reads: hourly pull from the head-end", {"README.md": "# Metering data platform\n\nHourly reads, load curve and forecast.\n", "jobs/meter_reads/pull.py": PULL, "config/meter_reads.yaml": SETTINGS.replace("4g", "3g"), "certs/meridian-root-2016.pem": cert(2016, "2016-01-15", "2027-01-15")}),
   ("b", "2026-11-26T13:10", "Jonas Peeters", "certs: add Meridian Internal Root 2026 (PKI-311)\n\nUsed by the billing gateway. The other clients follow later.", {"certs/meridian-root-2026.pem": cert(2026, "2026-11-01", "2036-11-01"), "config/billing_gateway.yaml": "headend:\n  ca_bundle: certs/meridian-root-2026.pem\n"}),
   ("m1", "2026-12-19T15:05", "Ines Claes", "meter reads: raise executor memory to 4g", {"config/meter_reads.yaml": SETTINGS})])

# ============================================================ 2. unpinned dependency silently skips records
rng = random.Random(77); logs, metrics, runs = [], [], []
claims, dq = [["service_date", "payer", "claims_loaded", "billed_amount", "loaded_at"]], [["run_ts", "check_name", "status", "observed", "expected"]]
start, end = T("2026-12-14T00:00"), T("2026-12-19T08:00"); payers = (("Aldine", 1310), ("Corvane", 2270), ("Mutua", 1480))
WARN = "edi-reader: skipped segment group with unknown qualifier REF*G9 (strict mode); claim dropped"
for i in range(-1, 5):
    d = T("2026-12-15T03:30") + timedelta(days=i); day = (d - timedelta(days=1)).date().isoformat(); broken = d >= T("2026-12-19T00:00")
    if d < start: continue
    logs.append(log(d - timedelta(minutes=4), "INFO", "cloudrun/claims-loader", "Starting claims-loader; edi-reader " + ("3.0.0" if broken else "2.9.4") + ", image claims-loader@" + ("sha256:91c0" if broken else "sha256:4f7a")))
    total = 0
    for name, base in payers:
        got = base + rng.randint(-60, 60); keep = got if not (broken and name == "Corvane") else round(got * .09)
        logs.append(log(d, "INFO", "cloudrun/claims-loader", f"File {name.lower()}_{day}.837 received: {got} claims in trailer; parsed {keep}"))
        if keep != got:
            logs += [log(d + timedelta(seconds=j), "WARNING", "cloudrun/claims-loader", WARN) for j in range(1, 41)]
            logs.append(log(d + timedelta(seconds=50), "WARNING", "cloudrun/claims-loader", f"edi-reader: {got - keep} claims dropped in {name.lower()}_{day}.837"))
        total += keep; claims.append([day, name, keep, round(keep * rng.uniform(212, 226), 2), iso(d + timedelta(minutes=3))])
    logs.append(log(d + timedelta(minutes=3), "INFO", "cloudrun/claims-loader", f"Wrote {total} claims to raw.claims for {day}; finished successfully"))
    runs += [run("claims_daily", "load_claims", d - timedelta(minutes=5), 480, "success"), run("claims_daily", "build_claims_mart", d + timedelta(minutes=30), 310, "success"), run("claims_daily", "dq_claims", d + timedelta(minutes=40), 40, "failed" if broken else "success", 1, "DQ check claims_vs_14d_median FAILED" if broken else None)]
    ratio = round(total / 5060, 2); dq.append([iso(d + timedelta(minutes=41)), "claims_vs_14d_median", "FAIL" if broken else "PASS", ratio, ">= 0.85"])
    if broken: logs.append(log(d + timedelta(minutes=41), "ERROR", "composer/claims_daily", f"DQ check claims_vs_14d_median FAILED for {day}: loaded={total} ratio={ratio} < 0.85"))
    for h in range(24):
        ts = d + timedelta(minutes=41, hours=h)
        if ts <= end: metrics.append([iso(ts), "custom.googleapis.com/dq/claims_ratio_to_median", "bq/mart.claims_daily", ratio])
REQ = "# claims-loader dependencies\ngoogle-cloud-bigquery==3.27.0\ngoogle-cloud-storage==2.19.0\nedi-reader>=2.9\npyyaml==6.0.2\n"
LOAD = '''"""Load daily 837 claim files into raw.claims."""
import logging

import edi_reader

log = logging.getLogger("claims-loader")


def load_file(name: str, payload: bytes) -> list[dict]:
    doc = edi_reader.parse(payload)
    log.info("File %s received: %s claims in trailer; parsed %s", name, doc.trailer_count, len(doc.claims))
    return [c.to_dict() for c in doc.claims]
'''
DOCKER = "FROM python:3.12-slim\nWORKDIR /app\nCOPY requirements.txt .\nRUN pip install --no-cache-dir -r requirements.txt\nCOPY . .\nCMD [\"python\", \"-m\", \"loader.main\"]\n"
bundle("solace-claims-volume",
  {"alert_id": "CLM-1219-0415", "source": "Data quality checks", "policy": "claims volume vs 14-day median", "fired_at": "2026-12-19T04:15:00Z", "resource": "bq/mart.claims_daily", "metric": "custom.googleapis.com/dq/claims_ratio_to_median",
   "condition": "value < 0.85", "observed_value": 0.58, "description": "Far fewer claims than usual were loaded for 2026-12-18. The payer remittance run starts at 10:00Z."},
  {"platform": "Solace Health claims platform", "observation_window": {"start": iso(start), "end": iso(end)}, "format_version": 1}, """
platform: solace-claims
gcp_project: sol-claims-prod
region: us-east4
tiers: {1: 'payments and regulatory', 2: 'reporting'}
slas:
  bq/mart.claims_daily: 'complete by 05:00Z, before the 10:00Z remittance run'
components:
- {id: ext/payer-files, type: external_feed, tier: 1, owner: 'vendor: payers', description: 'Daily 837 files from Aldine, Corvane and Mutua', upstream: []}
- {id: gcs/claims-inbox, type: gcs_bucket, tier: 1, owner: claims-data, description: 'Received files, kept 90 days', upstream: [ext/payer-files]}
- {id: cloudrun/claims-loader, type: cloud_run_job, tier: 1, owner: claims-data, description: 'Parses 837 files with edi-reader', upstream: [gcs/claims-inbox], code: 'loader/, requirements.txt, Dockerfile'}
- {id: bq/raw.claims, type: bigquery_table, tier: 1, owner: claims-data, description: 'Parsed claims', upstream: [cloudrun/claims-loader]}
- {id: composer/claims_daily, type: composer_dag, tier: 1, owner: claims-data, description: 'load_claims, build_claims_mart, dq_claims', upstream: [bq/raw.claims], code: 'dags/claims_daily.py'}
- {id: bq/mart.claims_daily, type: bigquery_table, tier: 1, owner: claims-data, description: 'Claims by day and payer', upstream: [composer/claims_daily]}
- {id: app/remittance, type: application, tier: 1, owner: payments, description: 'Pays providers from the mart at 10:00Z', upstream: [bq/mart.claims_daily]}
""", logs, metrics, runs,
  [{"ts": "2026-12-18T22:00:00Z", "kind": "image_build", "component": "cloudrun/claims-loader", "actor": "scheduled-rebuild", "summary": "Weekly base-image rebuild of claims-loader (no source change since 2026-12-02); image sha256:91c0", "details": {"reason": "security patches"}},
   {"ts": "2026-12-18T22:20:00Z", "kind": "deploy", "component": "cloudrun/claims-loader", "actor": "ci-deployer", "summary": "Deployed claims-loader image sha256:91c0", "details": {"previous": "sha256:4f7a"}},
   {"ts": "2026-12-18T13:00:00Z", "kind": "iam_policy_change", "component": "gcs/claims-inbox", "actor": "platform-admin", "summary": "Granted roles/storage.objectViewer to group:audit@solace.example.com", "details": {}}],
  [{"start": "2026-12-18T19:00:00Z", "end": "2026-12-18T19:50:00Z", "service": "Corvane file gateway", "provider": "Corvane status page", "region": "us", "status": "RESOLVED", "title": "Late delivery of outbound files", "updates": ["All files for 2026-12-18 were delivered complete by 01:10Z."]}],
  [{"id": "NOTE-88", "type": "vendor_notice", "created": "2026-12-16T09:00:00Z", "status": "open", "title": "edi-reader 3.0.0 released", "body": "Breaking: strict mode is now the default. Segment groups with qualifiers outside the base standard (for example payer-specific REF*G9) are skipped with a warning; 2.x accepted them. Pass strict=False to parse() to keep the 2.x behaviour.", "components": ["cloudrun/claims-loader"]},
   {"id": "INC-51", "type": "postmortem", "created": "2026-07-11T09:00:00Z", "status": "closed", "title": "Claims volume low: Corvane file truncated", "body": "Corvane sent a partial file. They sent it again and load_claims was repeated; the load replaces the day, so a repeat is safe.", "components": ["ext/payer-files", "bq/raw.claims"]}],
  {"raw.claims": claims, "ops.dq_results": dq},
  [("a", "2026-09-01T09:00", "Mara Quinn", "claims-loader: load 837 files", {"README.md": "# Claims platform\n", "loader/main.py": LOAD, "requirements.txt": REQ.replace("3.27.0", "3.25.0"), "Dockerfile": DOCKER, "dags/claims_daily.py": "# load_claims >> build_claims_mart >> dq_claims, daily at 03:25Z\n"}),
   ("b", "2026-12-02T10:00", "Mara Quinn", "deps: bigquery client 3.27.0", {"requirements.txt": REQ}),
   ("m1", "2026-12-18T11:30", "Owen Hale", "docs: how to read the claims mart", {"docs/mart.md": "Claims by service date and payer.\n"})])

# ============================================================ 3. false alarm: public holiday
rng = random.Random(9); logs, metrics, runs, trips = [], [], [], [["trip_date", "city", "trips", "completed", "loaded_at"]]
start, end = T("2026-12-20T00:00"), T("2026-12-25T10:30")
t = T("2026-12-20T00:00"); shape = [.18, .12, .08, .07, .1, .22, .55, .95, 1.1, .8, .62, .66, .74, .72, .7, .78, .98, 1.15, 1.05, .82, .66, .55, .42, .28]
while t <= end:
    f = .27 if t >= T("2026-12-25T00:00") else .62 if t.weekday() >= 5 else 1.0
    metrics.append([iso(t), "custom.googleapis.com/trips/per_hour", "pubsub/trip-events", round(14200 * shape[t.hour] * f * rng.uniform(.96, 1.04))])
    metrics.append([iso(t), "run.googleapis.com/request_error_ratio", "cloudrun/trip-gateway", round(rng.uniform(.0008, .0021), 4)])
    metrics.append([iso(t), "pubsub.googleapis.com/subscription/oldest_unacked_message_age", "pubsub/trip-events", rng.randint(1, 5)])
    runs.append(run("trips_hourly", "load_trips", t + timedelta(minutes=6), 95, "success"))
    logs.append(log(t + timedelta(minutes=8), "INFO", "dataflow/trips-stream", "Window closed: 0 late, 0 in dead-letter"))
    t += timedelta(hours=1)
for i in range(5):
    d = T("2026-12-20T00:00") + timedelta(days=i)
    for c, n in (("Porto", 61000), ("Braga", 29500), ("Lisbon", 118400)):
        k = round(n * (.62 if d.weekday() >= 5 else 1) * rng.uniform(.97, 1.03)); trips.append([d.date().isoformat(), c, k, round(k * .964), iso(d + timedelta(days=1, minutes=9))])
for y, k in ((2024, .26), (2025, .28)):
    for c, n in (("Porto", 57000), ("Braga", 27000), ("Lisbon", 111000)):
        trips.append([f"{y}-12-18", c, round(n * .99), round(n * .95), f"{y}-12-19T00:09:00Z"]); trips.append([f"{y}-12-25", c, round(n * k), round(n * k * .965), f"{y}-12-26T00:09:00Z"])
logs.append(log(T("2026-12-25T07:14"), "WARNING", "cloudrun/trip-gateway", "Slow response from maps provider (1.9 s), request completed"))
MON = 'resource "google_monitoring_alert_policy" "trips_low" {\n  display_name = "trips per hour far below normal"\n  # compares with the same hour on the previous four days; does not know public holidays\n  threshold    = 0.4\n  duration     = "3600s"\n}\n'
bundle("rota-holiday-trips",
  {"alert_id": "TRP-1225-0900", "source": "Cloud Monitoring", "policy": "trips per hour far below normal", "fired_at": "2026-12-25T09:00:00Z", "resource": "pubsub/trip-events", "metric": "custom.googleapis.com/trips/per_hour",
   "condition": "value < 40% of the same hour on previous days, for 1 hour", "observed_value": 2947, "description": "Trip events are about 70% below the previous days."},
  {"platform": "Rota Mobility trip platform", "observation_window": {"start": iso(start), "end": iso(end)}, "format_version": 1}, """
platform: rota-trips
gcp_project: rota-trips-prod
region: europe-southwest1
tiers: {1: 'riders and drivers', 2: 'analytics'}
slas:
  bq/mart.trips_daily: 'previous day complete by 01:00Z'
components:
- {id: app/rider-app, type: mobile_app, tier: 1, owner: rider-team, description: 'Rider app', upstream: []}
- {id: cloudrun/trip-gateway, type: cloud_run_service, tier: 1, owner: trips, description: 'Receives trip events', upstream: [app/rider-app]}
- {id: pubsub/trip-events, type: pubsub_topic, tier: 1, owner: trips, description: 'Trip events', upstream: [cloudrun/trip-gateway], code: 'terraform/monitoring.tf'}
- {id: dataflow/trips-stream, type: dataflow_job, tier: 1, owner: trips, description: 'Streams events to BigQuery', upstream: [pubsub/trip-events]}
- {id: bq/mart.trips_daily, type: bigquery_table, tier: 2, owner: analytics, description: 'Trips by day and city', upstream: [dataflow/trips-stream]}
""", logs, metrics, runs,
  [{"ts": "2026-12-23T17:00:00Z", "kind": "change_freeze", "component": "cloudrun/trip-gateway", "actor": "release-manager", "summary": "Holiday change freeze until 2027-01-02", "details": {}}],
  [{"start": "2026-12-25T06:50:00Z", "end": "2026-12-25T07:40:00Z", "service": "Maps provider", "provider": "Maps status page", "region": "eu", "status": "RESOLVED", "title": "Slower route responses", "updates": ["Requests were slower but succeeded."]}],
  [{"id": "OPS-640", "type": "change", "created": "2026-12-18T10:00:00Z", "status": "active", "title": "Holiday staffing and expected demand", "body": "25 December is a public holiday in Portugal. Demand forecast: 25-30% of a normal weekday, as in 2024 and 2025. Extra on-call is not needed.", "components": ["cloudrun/trip-gateway", "pubsub/trip-events"]},
   {"id": "INC-300", "type": "postmortem", "created": "2026-04-22T10:00:00Z", "status": "closed", "title": "Trips down 60%: expired push certificate", "body": "Riders could not log in; gateway error ratio rose to 0.31 at the same time.", "components": ["cloudrun/trip-gateway"]}],
  {"mart.trips_daily": trips},
  [("a", "2026-03-02T09:00", "Rui Matos", "trip platform", {"README.md": "# Trip platform\n", "terraform/monitoring.tf": MON}),
   ("m1", "2026-12-23T14:00", "Rui Matos", "gateway: log slow map responses", {"gateway/maps.py": "SLOW_S = 1.5  # log a warning above this\n"})])
