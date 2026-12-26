# Example incident bundles

Four incidents written by hand, each for a different fictional company. None comes from the simulator. In the three newer ones the story, tickets, code and
key log lines are written by hand, and `scripts/build_examples.py` fills in the repetitive telemetry around them. The expected answers are
folded below and in `scenarios/truth/example-*.json`, outside the bundles, so the agent never reads them.

## `kestrel-fx-revenue/`: hand-written, not produced by the simulator

This is a different company, platform and failure from the 17 simulated scenarios. It was written separately to
show that Sentinel works on any bundle in the [documented format](../docs/incident_format.md), not only on simulator
output. It also exercises the format's alternative inputs:
* the warehouse is plain CSV exports (`warehouse/<dataset>.<table>.csv`);
* the repository is a `git bundle` file;
* `storage.jsonl` and `schema_history.jsonl` are deliberately absent.

```bash
uv run sentinel validate examples/kestrel-fx-revenue
uv run sentinel investigate examples/kestrel-fx-revenue
```

**The platform:** Kestrel Retail, a fictional online retailer. A Cloud Run job loads daily FX rates from a vendor API
into `ref.fx_rates`. A Composer DAG builds `finance.revenue_daily` (revenue converted to USD) and runs data-quality
checks. A finance dashboard and the CFO's 06:00Z email read the table.

**The alert:** at 03:20Z the data-quality check finds daily USD revenue at about 4,300× its 28-day median. Nothing has
crashed, and every job reports success.

<details>
<summary>Expected diagnosis (spoiler; this file is outside the bundle, so the agent never reads it)</summary>

* **Verdict:** real incident. **Severity:** SEV2 (SEV1 also defensible): wrong numbers in tier-1 executive reporting,
  caught before the 06:00Z email.
* **Failure domain:** a data-contract change at an API dependency. `schema_contract`, `api_dependency` and
  `application_code_defect` are all reasonable labels.
* **Root cause:** commit `44475a7a33c2`, "fx-sync: migrate to OpenFX v2 endpoint", deployed to
  `cloudrun/fx-rates-sync` at 15:40Z on 12-15.
  - OpenFX v2 quotes rates as units of currency per 1 USD, which is the inverse of v1 (vendor notice VN-5).
  - The commit only changed the URL and kept the parsing. The code comment still says the API returns
    USD per unit.
  - So the 00:49Z run on 12-16 wrote inverted rates for rate date 2026-12-15 (INR 0.0118 became 84.39).
  - `revenue_daily` multiplied INR amounts by 84.39 instead of 0.0118.
* **Red herrings:**
  - Cloud Run job-start latency in asia-south1 overlapped the sync run, but it completed normally.
  - A retries bump to the same DAG was merged at 00:10Z.
  - An IAM grant on the `finance` dataset changed access, not data.
  - Past incident INC-77 had a similar revenue spike from CDC duplicates.
  - An OpenFX 503 on 12-14 was retried successfully.
* **Evidence a good diagnosis cites:**
  - the `rates:` log lines before and after the change;
  - `ref.fx_rates` values by date;
  - the commit diff and message;
  - vendor notice VN-5;
  - the DQ failure.

</details>

## `meridian-meter-reads/`: a connection that breaks with no change on our side

Meridian Energy pulls smart-meter reads every hour from an on-premises service. At 06:50Z the table is 103 minutes stale.

<details>
<summary>Expected answer (spoiler)</summary>

* **Real incident**, SEV1 or SEV2, authentication / connectivity.
* **Root cause:** the head-end moved to a certificate under the 2026 internal root at 05:58Z (PKI-311). The pull job's
  `ca_bundle` still points to the 2016 root, so TLS verification fails.
* **Fix:** in `config/meter_reads.yaml`, point `ca_bundle` to `certs/meridian-root-2026.pem`, which is already in the
  repository. Then load the missing hours. Turning off TLS verification is wrong (policy SP-12).
* **Red herrings:** an executor-memory deploy the day before, an Interconnect incident in another region, a past head-end overload.

</details>

## `solace-claims-volume/`: every job succeeds, records go missing

Solace Health loads daily insurance claim files. The volume check finds 58% of the usual number of claims.

<details>
<summary>Expected answer (spoiler)</summary>

* **Real incident**, SEV1 or SEV2. Code defect, configuration, contract and dependency are all reasonable labels.
* **Root cause:** `edi-reader>=2.9` is not pinned. The weekly image rebuild on 12-18 picked up 3.0.0, whose strict default skips
  claims with the qualifier `REF*G9`. Only the payer Corvane uses it.
* **Fix:** pin `edi-reader` below 3 in `requirements.txt` (or pass `strict=False`), rebuild, and load 12-18 again before the
  10:00Z remittance run.
* **Red herrings:** a late-files notice from Corvane (all files arrived complete), an IAM grant, a past truncated file.

</details>

## `rota-holiday-trips/`: a false alarm

Rota Mobility's trip events are about 70% below the previous days on the morning of 25 December.

<details>
<summary>Expected answer (spoiler)</summary>

* **False alarm.** 25 December is a public holiday. Demand is at the forecast 25-30% of a weekday (OPS-640), as in 2024 and
  2025, and errors, backlog and pipeline runs are normal.
* **Recommendation:** wait, with no patch. Making the alert aware of holidays is a sensible later improvement.
* **Red herrings:** a slow maps provider that morning, a past incident with a similar drop caused by an expired certificate.

</details>
