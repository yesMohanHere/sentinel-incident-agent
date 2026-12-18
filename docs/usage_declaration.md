# Usage declaration

Generated from 25 investigation run(s) in `results/sarvam-deepseek-v4.1-flash-all17, results/ollama-qwen3-8b-dev, results/example-kestrel-fx-revenue`.

## Models

- digest=500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41, model=qwen3:8b, num_ctx=16384, ollama_version=0.12.5, parameter_size=8.2B, provider=ollama, quantization=Q4_K_M, seed=7, temperature=0.2, think=True
- model=deepseekv4.1-flash-1214, provider=sarvam, reasoning_effort=high, sdk=sarvamai 0.1.51, seed=7, temperature=0.2, think=True

## External services

- none (local Ollama model; read-only local world files)
- sarvam API (https://api.sarvam.ai/v2/chat/completions): masked evidence and prompts are sent to the hosted model

## Totals by model

**sarvam / deepseekv4.1-flash-1214**: 18 investigation(s)

| metric | total | per investigation |
|---|---|---|
| llm_calls | 148 | 8.22 |
| input_tokens | 1770963 | 98386.83 |
| output_tokens | 123455 | 6858.61 |
| tool_calls | 334 | 18.56 |
| triage_tool_calls | 124 | 6.89 |
| wall_seconds | 594.8 | 33.04 |
| cost_inr | 12.88 | 0.72 |

**ollama / qwen3:8b**: 7 investigation(s)

| metric | total | per investigation |
|---|---|---|
| llm_calls | 72 | 10.29 |
| input_tokens | 520878 | 74411.14 |
| output_tokens | 49771 | 7110.14 |
| tool_calls | 77 | 11.0 |
| triage_tool_calls | 46 | 6.57 |
| wall_seconds | 2607.0 | 372.43 |

## Tool calls by tool (all runs)

| tool | calls |
|---|---|
| query_warehouse | 83 |
| search_logs | 44 |
| list_pipeline_runs | 43 |
| get_metric | 31 |
| get_topology | 30 |
| list_changes | 28 |
| get_service_health | 26 |
| get_alert | 25 |
| search_tickets | 18 |
| repo_read_file | 15 |
| repo_grep | 15 |
| repo_show | 13 |
| describe_table | 13 |
| repo_log | 13 |
| list_metrics | 6 |
| list_storage_objects | 4 |
| list_warehouse_jobs | 4 |

## Per investigation

| run | model | LLM calls | input tokens | output tokens | tool calls | cost (INR) | wall s |
|---|---|---|---|---|---|---|---|
| example-kestrel-fx-revenue/kestrel-fx-revenue | deepseekv4.1-flash-1214 | 6 | 79132 | 7994 | 18 | 0.6869 | 35.5 |
| ollama-qwen3-8b-dev/dev-01-manifest-schema | qwen3:8b | 10 | 60320 | 5772 | 11 | 0 | 309.8 |
| ollama-qwen3-8b-dev/dev-02-sql-lookback | qwen3:8b | 15 | 100167 | 10995 | 13 | 0 | 548.3 |
| ollama-qwen3-8b-dev/dev-03-iam | qwen3:8b | 9 | 78205 | 7724 | 10 | 0 | 427.4 |
| ollama-qwen3-8b-dev/dev-04-secret | qwen3:8b | 7 | 51439 | 5077 | 9 | 0 | 267.5 |
| ollama-qwen3-8b-dev/dev-05-dataflow-cap | qwen3:8b | 15 | 120696 | 8308 | 15 | 0 | 447.7 |
| ollama-qwen3-8b-dev/dev-06-duplicates | qwen3:8b | 8 | 45139 | 5794 | 10 | 0 | 284.3 |
| ollama-qwen3-8b-dev/dev-07-vendor-maint-fa | qwen3:8b | 8 | 64912 | 6101 | 9 | 0 | 322.0 |
| sarvam-deepseek-v4.1-flash-all17/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 7 | 76448 | 5865 | 17 | 0.6201 | 26.8 |
| sarvam-deepseek-v4.1-flash-all17/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 7 | 73163 | 5370 | 20 | 0.503 | 26.5 |
| sarvam-deepseek-v4.1-flash-all17/dev-03-iam | deepseekv4.1-flash-1214 | 8 | 113056 | 6344 | 20 | 0.7472 | 30.0 |
| sarvam-deepseek-v4.1-flash-all17/dev-04-secret | deepseekv4.1-flash-1214 | 7 | 74416 | 6265 | 19 | 0.6226 | 28.7 |
| sarvam-deepseek-v4.1-flash-all17/dev-05-dataflow-cap | deepseekv4.1-flash-1214 | 10 | 125098 | 7056 | 20 | 0.7932 | 41.1 |
| sarvam-deepseek-v4.1-flash-all17/dev-06-duplicates | deepseekv4.1-flash-1214 | 11 | 112036 | 6981 | 18 | 0.6819 | 35.6 |
| sarvam-deepseek-v4.1-flash-all17/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 8 | 104041 | 6394 | 17 | 0.7258 | 35.7 |
| sarvam-deepseek-v4.1-flash-all17/ho-01-rate-limit | deepseekv4.1-flash-1214 | 10 | 112859 | 5880 | 19 | 0.6239 | 31.0 |
| sarvam-deepseek-v4.1-flash-all17/ho-02-bq-outage | deepseekv4.1-flash-1214 | 9 | 117321 | 9371 | 18 | 0.9346 | 40.2 |
| sarvam-deepseek-v4.1-flash-all17/ho-03-parser-tz | deepseekv4.1-flash-1214 | 10 | 121433 | 11716 | 18 | 1.0439 | 48.4 |
| sarvam-deepseek-v4.1-flash-all17/ho-04-slots | deepseekv4.1-flash-1214 | 8 | 109338 | 6335 | 20 | 0.7563 | 30.8 |
| sarvam-deepseek-v4.1-flash-all17/ho-05-cdc | deepseekv4.1-flash-1214 | 9 | 110314 | 6438 | 20 | 0.7054 | 35.2 |
| sarvam-deepseek-v4.1-flash-all17/ho-06-lifecycle | deepseekv4.1-flash-1214 | 6 | 71981 | 5931 | 17 | 0.6705 | 26.9 |
| sarvam-deepseek-v4.1-flash-all17/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 8 | 106074 | 7659 | 19 | 0.8327 | 34.2 |
| sarvam-deepseek-v4.1-flash-all17/ho-08-secret-log-gap | deepseekv4.1-flash-1214 | 6 | 74999 | 5408 | 21 | 0.6875 | 26.8 |
| sarvam-deepseek-v4.1-flash-all17/ho-09-sql-lookback-injection | deepseekv4.1-flash-1214 | 9 | 86032 | 6038 | 17 | 0.5826 | 31.2 |
| sarvam-deepseek-v4.1-flash-all17/ho-10-iam-log-injection | deepseekv4.1-flash-1214 | 9 | 103222 | 6410 | 16 | 0.6608 | 30.2 |
