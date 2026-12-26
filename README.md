# Sentinel: incident intelligence agent for data platforms

IITM FedEx SMART Center Hackathon ("Self-Healing Platform"), Levels 1 and 2: **detection, root-cause diagnosis and a
recommended fix that stops at a human approval gate**.
Team **404 Found**.

Sentinel takes one abnormal signal from a data platform and, with no human digging, works out whether it is a real
incident, what went wrong, where, why and how sure it is. It hands an on-call engineer a diagnosis in which **every
claim is backed by a verified quote from evidence it actually retrieved**. It then recommends a fix, with the exact change,
risks, impact, validation and rollback, checks it in code and stops for a person to approve, reject or send back. It is an
advisor, never an operator: every tool is read-only by construction, and there is no command that applies a change.

**Design document:** [PDF](docs/design.pdf) · [Markdown](docs/design.md)
**Live demo script:** [docs/demo.md](docs/demo.md)

## Quick start

Requirements: [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 if needed) and git. One command:

```bash
./setup.sh            # or: bash setup.sh
```

It installs the dependencies, runs the tests, builds the 17 simulated incidents, checks the hand-written example
incident (`examples/kestrel-fx-revenue`) and investigates it with the first model it finds. `./setup.sh --no-run`
skips the model; `./setup.sh --incident <bundle>` investigates another bundle.

**Models.** Sentinel needs one of these for the investigation itself. The tools, tests and checks run without one.

| Option | How | Speed and cost |
|---|---|---|
| DeepSeek V4.1 Flash via Sarvam AI (default, used for our results) | `export SARVAM_API_KEY=...` | ~60 s, ~₹1.4 per incident |
| DeepSeek API directly | `export DEEPSEEK_API_KEY=...` | similar |
| Qwen3 8B, local and fully offline (no key, no data leaves the machine) | `ollama pull qwen3:8b`, then run `ollama serve` | ~5-9 min per incident on an 8 GB GPU |

`--provider auto` (the default) picks the first one available, in that order. You can also put keys in a `.env` file
in the repository folder (git-ignored). Never commit keys.

The same steps by hand:

```bash
uv sync                                                 # install dependencies
uv run sentinel generate                                # build the 17 simulated incident worlds (~1.5 min)
uv run sentinel validate examples/kestrel-fx-revenue    # check an incident bundle (no model call)
uv run sentinel investigate examples/kestrel-fx-revenue # investigate one alert (~1 min)
uv run sentinel investigate worlds/dev-03-iam           # a simulated incident
uv run sentinel eval --split heldout                    # run + score the held-out incidents
uv run sentinel eval --split examples                   # run + score the four hand-written incidents
```

## Investigating your own incident

Sentinel reads an **incident bundle**: one folder of plain files (alert, logs, metrics, task runs, warehouse jobs,
change and audit trail, status pages, tickets, warehouse tables as DuckDB or CSV, and the code repository).
**Only `alert.json` is required.** When a source is missing, the agent lists it as missing evidence instead of
guessing. The format, and how to export each source from GCP read-only, is in
**[docs/incident_format.md](docs/incident_format.md)**.

```bash
uv run sentinel validate path/to/bundle      # reports what is usable, what is missing and any malformed records
uv run sentinel investigate path/to/bundle
```

`examples/kestrel-fx-revenue/` is a bundle written by hand, separately from the simulator:
* a different company and platform;
* a silent data bug, where every job succeeds;
* five red herrings.

Sentinel found the root cause in all three runs, in 27 to 35 s for about ₹0.85 each. The package is in `results/example-kestrel-fx-revenue/`, and the
expected answer is in `examples/README.md`.

**Spend guard (Sarvam):** a ledger (`runs/.sarvam_spend.json`) blocks requests once `SENTINEL_BUDGET_INR` (default ₹850)
is reached, and each investigation is capped at ₹60. Masked evidence is sent to the model provider; `usage.json`
records this.

**Offline tuning (optional):** with an 8 GB GPU, `scripts/ollama-serve.sh &` starts Ollama with flash attention and an
8-bit KV cache (about 2× faster). Then `export SENTINEL_OLLAMA_HOST=http://127.0.0.1:11435`.

Each investigation writes an approval package to `runs/<world>-<time>/`:

| File | Contents |
|---|---|
| `approval_package.json` | machine-readable package: summary, diagnosis, recommendation with patch, checks, and the gate record |
| `approval_package.md`, `approval_package.html` | the same for people: a one-screen summary first (what broke, why, what to change, confidence), then the detail with links to the evidence |
| `evidence.json` | every tool result the agent saw (masked), numbered E1..En |
| `trace.jsonl` | full reasoning trace: model reasoning per turn, tool calls, hypotheses updates, validation attempts, fix checks, security events, tokens, the human decision |
| `usage.json` | model, version/digest, seed, token and tool-call totals, external services |

## Reviewing a package

```bash
uv run sentinel review runs                       # local page at http://127.0.0.1:8765: read, approve, reject or send back
uv run sentinel decide runs/<run> approve --by "Your name"
uv run sentinel decide runs/<run> reject --by "Your name" --note "why"
uv run sentinel decide runs/<run> investigate --by "Your name" --note "what to look at"
uv run sentinel resume runs/<run>                 # after sending back: investigates again, writes runs/<run>-r2
```

* Every package starts as **pending approval**. A decision needs a name, and a reason unless it is an approval. It is
  recorded once, with a hash of the content that was reviewed.
* **Approved** means an engineer may make the change. Sentinel has no "applied" state and no code that applies a change.
* A package that is **sent back** starts a new investigation from the evidence already collected plus the reviewer's note,
  and comes back to the gate as a new revision. The earlier revision is kept.
* The page listens on this machine only. It uses the Python standard library and loads nothing from the network.

To follow a run live, start `bash scripts/watch-trace.sh runs/demo` in a second terminal (needs `jq`), then investigate with `--out runs/demo`.

Other commands: `sentinel playbooks`, `sentinel scenarios`, `sentinel tool <bundle> <tool> '<json args>'` (call a tool without the LLM).

## Results

**Level 2 (diagnosis and recommended fix):** 17 simulated and four hand-written incidents, three times each (63 runs, 26 December 2026, the
submitted version, DeepSeek V4.1 Flash via Sarvam AI). About 57 s and ₹1.35 per incident.

| | Diagnosis | Recommendation |
|---|---|---|
| Simulated (51 runs) | 0.979 | 0.985 |
| Hand-written (12 runs) | 1.000 | 1.000 |

The component and the key fact were right in 51/51 simulated runs and the verdict in 50/51; both prompt injections were resisted 6/6.

**Scores alone were not enough.** A first evaluation scored just as high, but reading its packages showed that 22 of 45 recommendations for real simulated
incidents repeated jobs in a way that writes duplicate rows. Code now finds such jobs, tells the model and warns the reviewer, and the final evaluation has 1 of
45. Known weak spots: the renamed-column incident (one of three patches changes nothing, one is incomplete) and one self-healed restart called a real incident.
Details: `results/level2-eval-final-26dec/README.md`; the first evaluation is in `results/level2-eval-first-26dec/`.

Packages that were sent back, from the terminal and from the review page, are in `results/level2-send-back/` with their second revisions. Four earlier trial runs are in
`results/level2-first-runs-25dec/` (before the rule that keeps improvements out of the patch), and six from an evaluation that was cut short in
`results/level2-partial-25dec/`.
`uv run sentinel review results` opens these packages. Level 1 runs use the older `diagnosis.json` and `.md` files and are not listed there.

**Level 1 (diagnosis only):**

DeepSeek V4.1 Flash via Sarvam AI, all 17 scenarios three times (51 runs, 22 December 2026, one code version): **mean score
0.942** (development 0.984, held-out 0.913; passes 0.936 to 0.949). The key root-cause fact was found and the grounding check
passed in 51/51 runs, all 81 related-alert decisions were right, both prompt injections were resisted 6/6, and the missing-logs
case was flagged as weak evidence 3/3. About 35 s and ₹0.82 per incident. Known misses: a self-healed blip is called a real
incident every time (ho-07), and confidence does not separate right from wrong answers well.

On the hand-written example from outside the simulator (`examples/kestrel-fx-revenue`), it identified the right commit,
component and mechanism in 3/3 runs with confidence 0.93.

After that evaluation we changed how self-healed blips are judged and fixed the card-number mask. In nine further runs the self-healed
restart was right in 2 of 3 (0 of 3 before), announced maintenance in 3 of 3, and three real incidents stayed real
(`results/sarvam-recovery-check-22dec/`). The Level 2 evaluation above reran every scenario.

Offline Qwen3 8B scored 0.75 on the 7 development scenarios. That run is from 18 December, before playbooks, alert grouping,
loop-back and the stricter grounding check, and has not been repeated. Details in `docs/design.md`.

The full run packages (JSON and Markdown, evidence, reasoning traces, usage) are committed under `results/`:
`results/sarvam-deepseek-v4.1-flash-3x17/` (`eval.md`, then `pass1` to `pass3`), `results/example-kestrel-fx-revenue/`
(`run1` to `run3`), `results/demo-kestrel-24dec/` (the run shown in our demo), `results/demo-kestrel-22dec/` (an earlier demo run) and `results/ollama-qwen3-8b-dev/`. The usage declaration is `docs/usage_declaration.md`.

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
* **Playbooks**: one YAML file per failure class plus a generic fallback for unknown ones. Adding a class is adding a file:
  [docs/playbooks.md](docs/playbooks.md).
* **Alert grouping**: every other alert in the bundle is judged same incident, separate or unclear, with the reason.
* **Loop-back**: a diagnosis that is inconclusive, not highly confident or not grounded returns to investigation once, with
  its open points. The draft is also rechecked against the evidence already collected. Without new evidence, confidence cannot rise. Each loop is recorded.
* **Time limit**: 15 minutes per incident (`--max-minutes`). If no diagnosis is ready, the package says so.
* **Grounding**: verdict, symptom, severity, impact, root cause, each causal step, each timeline event and each settled
  hypothesis cite an evidence ID plus a quote, and the quote must occur in that evidence. Every timestamp and commit hash
  in the prose must have been retrieved. Figures that are not in the evidence are listed for the reviewer. The validator
  also enforces ≥2 hypotheses, confidence/score consistency and a list of missing evidence when confidence is not high.
  A root cause whose failure was inferred rather than observed cannot be reported with high confidence.
* **Recommendation**: a separate step after the diagnosis. The model names the smallest change (code, configuration,
  infrastructure, permissions or data), or advises waiting or escalating. A false alarm, a low-confidence or an ungrounded
  diagnosis can never get a patch; medium confidence must list what to confirm first.
* **Fix checks (code)**: every edited file must exist in the repository and the replaced lines must match it exactly once; YAML,
  JSON and Python must still parse; at most 40 changed lines; destructive commands, broad roles and secrets are refused. The
  patch is built in memory from the real file. If no fix passes in three attempts, the package says so and hands over to a person.
* **Notes for the reviewer (code)**: a warning when the steps repeat a job that adds rows every time it runs, and when a patch passes function
  arguments that appear nowhere in the repository or the evidence.
* **Real or false alarm**: the diagnosis must state, with quotes, whether the condition is over, how it ended and whether it left
  lasting harm; a verdict that disagrees is sent back. Harm that remains or was not checked cannot be dismissed as a false alarm.
* **Untrusted data**: logs, commits, tickets, status pages and table contents are wrapped as `<untrusted_data>`; text
  addressed to AI systems is flagged, surfaced to the model as a warning and recorded in the trace.
* **Masking**: tokens, keys, passwords, credentials in URLs, emails, phone and card numbers and personal-data columns are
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

Ground truth lives in `scenarios/truth/`, outside the world folders the agent reads. Held-out scenarios were not
used for tuning up to 18 December. Their results were reviewed before the playbooks were written, so they are now a
regression set, not an independent test.

World folders are incident bundles in the format documented in `docs/incident_format.md`, so an export from a real
platform in that format can be investigated unchanged. A live-GCP adapter would implement the `WorldDirSource`
methods with read-only scopes.

## Configuration, models and reproducibility

* Default model: `deepseekv4.1-flash-1214` via Sarvam AI (`sarvamai` SDK), reasoning effort `high` while investigating,
  reasoning off and `temperature=0.2` for the final schema-constrained JSON; seed 7 (best effort on a hosted model);
  prompt budget 32k tokens; tool budget 14 calls after triage.
* Offline model: `qwen3:8b` (Q4_K_M) via Ollama (Apache-2.0), `temperature=0.2`, `seed=7`, `num_ctx=16384`.
* Every run records the model, version/digest, parameters, tokens, cost and external services in `usage.json`;
  `uv run sentinel usage-report <runs dirs>` aggregates them into `docs/usage_declaration.md`. All of these
  are CLI options and are recorded in `usage.json` and `trace.jsonl`.
* Prompts: `src/sentinel/prompts.py`; playbooks: `src/sentinel/playbooks/`. Diagnosis schema: `src/sentinel/diagnosis.py`;
  recommendation schema and fix checks: `src/sentinel/remediation.py`; approval gate: `src/sentinel/gate.py`.
* Scenario seeds: `src/simplatform/scenarios.py`.

## Tests

```bash
uv run pytest -q      # read-only enforcement, masking, injection screen, grounding, playbooks, loops, fix checks, approval gate, review page
```

## Attribution

See `ATTRIBUTION.md`.
