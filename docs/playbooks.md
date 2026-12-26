# Failure-class playbooks: how they work and how to add one

A playbook is a short YAML file that tells the agent **how to investigate** one class of failure. It holds questions
and checks, never answers: no incident IDs, table names, error strings or expected causes.

`uv run sentinel playbooks` lists them; `uv run sentinel playbooks --show gcp_service` prints one.

## How the agent uses them

1. The list of failure domains in the prompt and in the output schema is built from the playbook files.
2. After triage the agent records at least two competing hypotheses, each with a failure domain.
3. The runtime hands it the playbook of each domain, once, and logs that in `trace.jsonl` (`"type": "playbook"`).
4. The agent uses the questions, checks, confirming signs and exclusions to test the hypotheses.
5. When a fix is recommended, the agent gets the `remediation` guidance of the diagnosed class.
6. The package lists the playbooks used (`playbooks_used`).

**Unknown failures.** A hypothesis that fits no class gets `generic.yaml` (domain `other`). It works backwards from the
symptom to the first abnormal event, and asks for low confidence when only timing links cause and effect.

## Adding a failure class

1. Copy an existing file, for example `src/sentinel/playbooks/data_pipeline.yaml`.
2. Fill in every field:

| Field | Content |
|---|---|
| `id` | lower_snake_case; becomes the `failure_domain` value |
| `title` | short name |
| `definition` | one sentence saying what makes this the **root cause** |
| `signals` | what it typically looks like |
| `questions` | what separates it from similar classes |
| `checks` | read-only tools to use, and what to look for |
| `confirms` | what would prove it |
| `rules_out` | what would exclude it, and which class to consider instead |
| `remediation` | optional: how to choose a safe fix for this class. Without it, the generic guidance is used |

3. Save it in `src/sentinel/playbooks/`, or in any folder passed with `--playbooks <folder>` (or `SENTINEL_PLAYBOOKS`).
   A file with an existing `id` replaces the built-in one.
4. Run `uv run sentinel playbooks --extra <folder>`. Incomplete files are refused with the reason.

No agent code changes. `tests/test_agent_flow.py::test_new_failure_class_needs_only_a_file` proves it with a class the
agent has never seen. If the class needs a new data source, add a read-only handler to `src/sentinel/tools.py`; every
tool result passes through the same masking, injection screen and evidence store.
