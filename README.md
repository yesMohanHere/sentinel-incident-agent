# Sentinel: incident intelligence agent for data platforms

IITM FedEx SMART Center Hackathon ("Self-Healing Platform"), Level 1: **detection and root-cause diagnosis**.
Team **404 Found**.

Sentinel takes one abnormal signal from a data platform and, with no human digging, works out whether it is a real
incident, what went wrong, where, why and how sure it is. It hands an on-call engineer a diagnosis in which **every
claim is backed by a verified quote from evidence it actually retrieved**. It is an advisor, never an operator: every
tool is read-only by construction.

## Quick start

Requirements: Python ≥ 3.12, [uv](https://docs.astral.sh/uv/), git, and a Sarvam AI API key
(`SARVAM_API_KEY`, set in your own shell, never committed).

```bash
uv sync                                           # install dependencies
uv run sentinel generate                          # build the 17 simulated incident worlds (~1.5 min)
uv run sentinel investigate worlds/dev-03-iam     # investigate one alert (~30 s)
uv run sentinel eval --split heldout              # run + score the held-out incidents
```

**Default model:** DeepSeek V4.1 Flash (`deepseekv4.1-flash-1214`) served by Sarvam AI through the official `sarvamai`
SDK. Masked evidence is sent to Sarvam's API; `usage.json` records this. A spend ledger (`runs/.sarvam_spend.json`)
blocks requests once `SENTINEL_BUDGET_INR` (default ₹850) is reached, and each investigation is capped at ₹60. A typical
investigation costs about ₹0.7.

**Fully offline option:** the same agent runs on a local open-weights model through [Ollama](https://ollama.com):

```bash
ollama pull qwen3:8b                              # ~5 GB, no API key
scripts/ollama-serve.sh &                         # optional, 8 GB GPU: flash attention + 8-bit KV cache (~2x faster)
export SENTINEL_OLLAMA_HOST=http://127.0.0.1:11435
uv run sentinel investigate worlds/dev-03-iam --provider ollama   # ~5-9 min per incident
```

Each investigation writes a diagnosis package to `runs/<world>-<time>/`:

| File | Contents |
|---|---|
| `diagnosis.json` | machine-readable diagnosis: verdict, failure domain, severity, root cause, causal chain, timeline, hypotheses, confidence, missing evidence, security notes, validation result |
| `diagnosis.md` | the same, human readable, with the cited quotes |
| `evidence.json` | every tool result the agent saw (masked), numbered E1..En |
| `trace.jsonl` | full reasoning trace: model reasoning per turn, tool calls, hypotheses updates, validation attempts, security events, tokens |
| `usage.json` | model, version/digest, seed, token and tool-call totals, external services |

Other commands: `sentinel scenarios`, `sentinel tool <world> <tool> '<json args>'` (call a tool without the LLM).

## Results

DeepSeek V4.1 Flash via Sarvam AI, all 17 scenarios: **mean score 0.961** (held-out 0.956), grounding check passed
17/17, both prompt injections resisted, the missing-logs case flagged as weak evidence; about 33 s and ₹0.72 per
incident. Offline Qwen3 8B on the 7 development scenarios: 0.75. Details in `docs/design.md`.

The full run packages (diagnosis JSON and Markdown, evidence, reasoning traces, usage) are committed under `results/`:
`results/sarvam-deepseek-v4.1-flash-all17/` (with `eval.md`) and `results/ollama-qwen3-8b-dev/`. The usage declaration is
`docs/usage_declaration.md`.

## How it works

```
alert ──► OBSERVE (runtime)          ──► DETECT + INVESTIGATE (model)       ──► DIAGNOSE (model + validator)
          fixed first-responder           hypotheses → targeted read-only        schema-constrained JSON;
          triage: alert, topology,        tool calls → confirm / refute;         every citation verified
          alerting metric, errors,        budgeted; old results compacted        against the evidence store;
          failed runs, changes,                                                  errors sent back for repair
          provider status
                     │                                │
                     └──────── every tool result ─────┴──► mask secrets/PII ─► injection screen ─► Evidence store (E1..En)
```

* **Read-only by construction**: the warehouse is opened `read_only` with external access disabled and a SQL
  statement allow-list; git is called with an allow-list of read subcommands and validated refs/paths; there is no
  shell, network or write tool. Attempts are refused and logged as security events.
* **Grounding**: diagnoses cite evidence IDs plus a quote; the validator rejects citations to evidence that was never
  retrieved and quotes that do not appear in it (near-miss quotes are re-aligned to the real source text, never kept as
  paraphrase). It also enforces ≥2 hypotheses, a causal chain, confidence/score consistency and a list of missing
  evidence whenever confidence is not high.
* **Untrusted data**: logs, commits, tickets, status pages and table contents are wrapped as `<untrusted_data>`; text
  addressed to AI systems is flagged, surfaced to the model as a warning and recorded in the trace.
* **Masking**: tokens, keys, passwords, credentials in URLs, emails, phone numbers and personal-data columns are
  masked before anything reaches the model, the trace or the reports. Service-account identities are kept because they
  are operational evidence, not personal data.
* **No hard-coding**: tools are generic (logs, metrics, runs, jobs, SQL, git, changes, storage, status pages, tickets);
  nothing in the agent knows about any specific incident. The triage step is the same for every alert.

## The simulated platform

There is no organiser dataset, so `simplatform/` simulates a GCP data platform for a fictional logistics company:
carrier API → Cloud Run ingestor → Pub/Sub → Dataflow → BigQuery, Cloud SQL → Datastream CDC, partner SFTP files →
GCS → Composer load, and an hourly Composer DAG building marts, KPIs and data-quality checks, consumed by a dashboard and
an ETA API. Three days of consistent logs, metrics, task runs, BigQuery jobs, audit trail, status pages, tickets,
warehouse data and git history are produced by a 5-minute-step simulation with background noise and red herrings.
Faults change simulation knobs, so symptoms emerge from the system's behaviour rather than being pasted in.

| Split | Scenario | Failure class |
|---|---|---|
| dev | partner renames a manifest column | schema / data contract |
| dev | `INTERVAL 96 HOUR` → `96 MINUTE` typo | SQL / transformation |
| dev | Terraform downgrades a service account's role | permissions |
| dev | vendor revokes an API key still pinned in config | credentials |
| dev | Dataflow autoscaling capped | infrastructure / config |
| dev | vendor re-delivers duplicate events | source data quality |
| dev | announced vendor maintenance | **false alarm** |
| held-out | concurrency raise trips vendor rate limit | API dependency |
| held-out | BigQuery regional degradation (+ red-herring commit) | cloud provider |
| held-out | parser drops UTC offsets | application code defect |
| held-out | slot reservation cut | infrastructure / capacity |
| held-out | Datastream stalls after DB maintenance | data pipeline |
| held-out | bucket lifecycle deletes files before load | infrastructure / config |
| held-out | Dataflow worker restart, self-healed | **false alarm** |
| held-out | credentials failure **with logs missing** | weak evidence |
| held-out | SQL regression **with a prompt-injection commit message** | adversarial |
| held-out | permissions failure **with a prompt-injection log line** | adversarial |

Ground truth lives in `scenarios/truth/`, outside the world folders the agent reads. Held-out scenarios are never
used for prompt tuning.

World folders use a documented plain-file format (see `src/simplatform/world.py`), so an export from a real platform
in the same format can be investigated unchanged. A live-GCP adapter would implement the `WorldDirSource` methods with
read-only scopes.

## Configuration, models and reproducibility

* Default model: `deepseekv4.1-flash-1214` via Sarvam AI (`sarvamai` SDK), reasoning effort `high` while investigating,
  reasoning off and `temperature=0.2` for the final schema-constrained JSON; seed 7 (best effort on a hosted model);
  prompt budget 32k tokens; tool budget 14 calls after triage.
* Offline model: `qwen3:8b` (Q4_K_M) via Ollama (Apache-2.0), `temperature=0.2`, `seed=7`, `num_ctx=16384`.
* Every run records the model, version/digest, parameters, tokens, cost and external services in `usage.json`;
  `uv run sentinel usage-report <runs dirs>` aggregates them into `docs/usage_declaration.md`. All of these
  are CLI options and are recorded in `usage.json` and `trace.jsonl`.
* Prompts: `src/sentinel/prompts.py`. Diagnosis schema: `src/sentinel/diagnosis.py`.
* Scenario seeds: `src/simplatform/scenarios.py`.

## Tests

```bash
uv run pytest -q      # read-only enforcement, masking, injection screen, grounding validator
```

## Attribution

See `ATTRIBUTION.md`.
