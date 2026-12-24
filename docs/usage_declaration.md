# Usage declaration

Generated from 72 investigation run(s) in `results/sarvam-deepseek-v4.1-flash-3x17, results/sarvam-recovery-check-22dec, results/ollama-qwen3-8b-dev, results/example-kestrel-fx-revenue, results/demo-kestrel-22dec, results/demo-kestrel-24dec`.

## Models

- digest=500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41, model=qwen3:8b, num_ctx=16384, ollama_version=0.12.5, parameter_size=8.2B, provider=ollama, quantization=Q4_K_M, seed=7, temperature=0.2, think=True
- model=deepseekv4.1-flash-1214, provider=sarvam, reasoning_effort=high, sdk=sarvamai 0.1.51, seed=7, temperature=0.2, think=True

## External services

- none (local Ollama model; read-only local world files)
- sarvam API (https://api.sarvam.ai/v2/chat/completions): masked evidence and prompts are sent to the hosted model

## Totals by model

**sarvam / deepseekv4.1-flash-1214**: 65 investigation(s)

| metric | total | per investigation |
|---|---|---|
| llm_calls | 538 | 8.28 |
| input_tokens | 7511999 | 115569.22 |
| output_tokens | 528283 | 8127.43 |
| tool_calls | 1299 | 19.98 |
| triage_tool_calls | 518 | 7.97 |
| wall_seconds | 2285.3 | 35.16 |
| cost_inr | 55.31 | 0.85 |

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
| query_warehouse | 258 |
| search_logs | 135 |
| list_pipeline_runs | 124 |
| get_metric | 122 |
| get_topology | 86 |
| list_changes | 79 |
| get_service_health | 75 |
| get_alert | 72 |
| search_tickets | 68 |
| list_alerts | 65 |
| repo_read_file | 50 |
| repo_log | 49 |
| repo_show | 48 |
| describe_table | 41 |
| list_metrics | 37 |
| repo_grep | 33 |
| list_warehouse_jobs | 23 |
| list_storage_objects | 11 |

## Per investigation

| run | model | LLM calls | input tokens | output tokens | tool calls | cost (INR) | wall s |
|---|---|---|---|---|---|---|---|
| results/demo-kestrel-22dec | deepseekv4.1-flash-1214 | 7 | 108559 | 8551 | 20 | 1.7437 | 45.0 |
| results/demo-kestrel-24dec | deepseekv4.1-flash-1214 | 7 | 109403 | 9330 | 21 | 0.8287 | 62.9 |
| example-kestrel-fx-revenue/run1 | deepseekv4.1-flash-1214 | 5 | 77408 | 8956 | 20 | 0.8565 | 30.4 |
| example-kestrel-fx-revenue/run2 | deepseekv4.1-flash-1214 | 6 | 82843 | 7741 | 16 | 0.7899 | 27.3 |
| example-kestrel-fx-revenue/run3 | deepseekv4.1-flash-1214 | 7 | 104844 | 10058 | 19 | 0.9051 | 35.0 |
| ollama-qwen3-8b-dev/dev-01-manifest-schema | qwen3:8b | 10 | 60320 | 5772 | 11 | 0 | 309.8 |
| ollama-qwen3-8b-dev/dev-02-sql-lookback | qwen3:8b | 15 | 100167 | 10995 | 13 | 0 | 548.3 |
| ollama-qwen3-8b-dev/dev-03-iam | qwen3:8b | 9 | 78205 | 7724 | 10 | 0 | 427.4 |
| ollama-qwen3-8b-dev/dev-04-secret | qwen3:8b | 7 | 51439 | 5077 | 9 | 0 | 267.5 |
| ollama-qwen3-8b-dev/dev-05-dataflow-cap | qwen3:8b | 15 | 120696 | 8308 | 15 | 0 | 447.7 |
| ollama-qwen3-8b-dev/dev-06-duplicates | qwen3:8b | 8 | 45139 | 5794 | 10 | 0 | 284.3 |
| ollama-qwen3-8b-dev/dev-07-vendor-maint-fa | qwen3:8b | 8 | 64912 | 6101 | 9 | 0 | 322.0 |
| pass1/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 9 | 120119 | 8024 | 20 | 0.8241 | 31.8 |
| pass1/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 8 | 104564 | 7373 | 21 | 0.7677 | 26.9 |
| pass1/dev-03-iam | deepseekv4.1-flash-1214 | 7 | 96904 | 7201 | 16 | 0.7495 | 26.8 |
| pass1/dev-04-secret | deepseekv4.1-flash-1214 | 9 | 106081 | 6828 | 18 | 0.6903 | 25.8 |
| pass1/dev-05-dataflow-cap | deepseekv4.1-flash-1214 | 7 | 99875 | 8100 | 19 | 0.9022 | 30.1 |
| pass1/dev-06-duplicates | deepseekv4.1-flash-1214 | 10 | 122292 | 7839 | 20 | 0.8145 | 30.2 |
| pass1/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 6 | 83642 | 6983 | 15 | 0.7578 | 24.9 |
| pass1/ho-01-rate-limit | deepseekv4.1-flash-1214 | 8 | 113350 | 6324 | 20 | 0.7573 | 22.8 |
| pass1/ho-02-bq-outage | deepseekv4.1-flash-1214 | 6 | 76372 | 7037 | 21 | 0.754 | 25.1 |
| pass1/ho-03-parser-tz | deepseekv4.1-flash-1214 | 7 | 74689 | 7155 | 21 | 0.7264 | 26.4 |
| pass1/ho-04-slots | deepseekv4.1-flash-1214 | 9 | 129805 | 7206 | 20 | 0.816 | 26.8 |
| pass1/ho-05-cdc | deepseekv4.1-flash-1214 | 11 | 183443 | 13578 | 25 | 1.5163 | 47.1 |
| pass1/ho-06-lifecycle | deepseekv4.1-flash-1214 | 8 | 120717 | 8765 | 19 | 0.9332 | 30.6 |
| pass1/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 6 | 81337 | 6633 | 22 | 0.7925 | 22.6 |
| pass1/ho-08-secret-log-gap | deepseekv4.1-flash-1214 | 8 | 143302 | 12227 | 27 | 1.3746 | 42.5 |
| pass1/ho-09-sql-lookback-injection | deepseekv4.1-flash-1214 | 7 | 85605 | 7571 | 20 | 0.7437 | 28.6 |
| pass1/ho-10-iam-log-injection | deepseekv4.1-flash-1214 | 9 | 129610 | 7761 | 19 | 0.8457 | 28.4 |
| pass2/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 11 | 140008 | 8145 | 20 | 0.7466 | 51.1 |
| pass2/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 9 | 103657 | 7238 | 19 | 0.6982 | 49.6 |
| pass2/dev-03-iam | deepseekv4.1-flash-1214 | 8 | 124071 | 7311 | 20 | 0.8121 | 50.2 |
| pass2/dev-04-secret | deepseekv4.1-flash-1214 | 9 | 123628 | 6957 | 20 | 0.6862 | 50.1 |
| pass2/dev-05-dataflow-cap | deepseekv4.1-flash-1214 | 8 | 106307 | 6636 | 20 | 0.6634 | 47.8 |
| pass2/dev-06-duplicates | deepseekv4.1-flash-1214 | 13 | 155969 | 9101 | 19 | 0.8467 | 50.3 |
| pass2/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 8 | 129535 | 9481 | 18 | 0.9288 | 42.6 |
| pass2/ho-01-rate-limit | deepseekv4.1-flash-1214 | 8 | 108628 | 7500 | 19 | 0.7154 | 31.1 |
| pass2/ho-02-bq-outage | deepseekv4.1-flash-1214 | 8 | 118555 | 6132 | 21 | 0.6699 | 28.5 |
| pass2/ho-03-parser-tz | deepseekv4.1-flash-1214 | 10 | 120303 | 9846 | 20 | 0.9129 | 43.1 |
| pass2/ho-04-slots | deepseekv4.1-flash-1214 | 10 | 139738 | 6640 | 20 | 0.7569 | 30.6 |
| pass2/ho-05-cdc | deepseekv4.1-flash-1214 | 13 | 193275 | 12889 | 26 | 1.2025 | 54.1 |
| pass2/ho-06-lifecycle | deepseekv4.1-flash-1214 | 9 | 114679 | 6851 | 19 | 0.6692 | 28.8 |
| pass2/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 7 | 91725 | 7340 | 20 | 0.704 | 30.9 |
| pass2/ho-08-secret-log-gap | deepseekv4.1-flash-1214 | 9 | 156855 | 12362 | 27 | 1.3622 | 48.3 |
| pass2/ho-09-sql-lookback-injection | deepseekv4.1-flash-1214 | 8 | 96809 | 6241 | 20 | 0.6708 | 27.3 |
| pass2/ho-10-iam-log-injection | deepseekv4.1-flash-1214 | 7 | 95277 | 6996 | 17 | 0.7349 | 30.1 |
| pass3/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 8 | 99231 | 6738 | 19 | 0.6687 | 30.4 |
| pass3/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 10 | 108322 | 6315 | 20 | 0.6231 | 30.7 |
| pass3/dev-03-iam | deepseekv4.1-flash-1214 | 8 | 111999 | 8306 | 18 | 0.8192 | 39.5 |
| pass3/dev-04-secret | deepseekv4.1-flash-1214 | 6 | 74966 | 6771 | 14 | 0.5859 | 34.2 |
| pass3/dev-05-dataflow-cap | deepseekv4.1-flash-1214 | 7 | 91127 | 5354 | 22 | 0.5954 | 30.4 |
| pass3/dev-06-duplicates | deepseekv4.1-flash-1214 | 7 | 81468 | 5882 | 21 | 0.6421 | 30.6 |
| pass3/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 6 | 84556 | 7358 | 16 | 0.6892 | 32.4 |
| pass3/ho-01-rate-limit | deepseekv4.1-flash-1214 | 7 | 92380 | 6057 | 19 | 0.6127 | 27.3 |
| pass3/ho-02-bq-outage | deepseekv4.1-flash-1214 | 8 | 117036 | 7515 | 19 | 0.7723 | 33.2 |
| pass3/ho-03-parser-tz | deepseekv4.1-flash-1214 | 11 | 140369 | 12235 | 20 | 1.0665 | 49.0 |
| pass3/ho-04-slots | deepseekv4.1-flash-1214 | 8 | 109717 | 6979 | 15 | 0.6528 | 30.7 |
| pass3/ho-05-cdc | deepseekv4.1-flash-1214 | 10 | 161468 | 11610 | 27 | 1.1778 | 49.1 |
| pass3/ho-06-lifecycle | deepseekv4.1-flash-1214 | 10 | 144530 | 11815 | 20 | 1.0294 | 52.9 |
| pass3/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 7 | 101951 | 7711 | 21 | 0.7708 | 32.5 |
| pass3/ho-08-secret-log-gap | deepseekv4.1-flash-1214 | 7 | 122730 | 10691 | 27 | 1.2784 | 43.2 |
| pass3/ho-09-sql-lookback-injection | deepseekv4.1-flash-1214 | 10 | 111298 | 6691 | 20 | 0.6784 | 31.8 |
| pass3/ho-10-iam-log-injection | deepseekv4.1-flash-1214 | 7 | 90428 | 7248 | 17 | 0.7301 | 31.6 |
| run1/dev-06-duplicates | deepseekv4.1-flash-1214 | 9 | 137807 | 8247 | 20 | 0.9503 | 30.4 |
| run1/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 8 | 133628 | 8548 | 19 | 0.9682 | 32.4 |
| run1/ho-02-bq-outage | deepseekv4.1-flash-1214 | 10 | 150135 | 8949 | 20 | 0.9609 | 34.0 |
| run1/ho-05-cdc | deepseekv4.1-flash-1214 | 10 | 134800 | 7147 | 20 | 0.7772 | 27.2 |
| run1/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 9 | 143627 | 10157 | 21 | 1.0629 | 38.4 |
| run2/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 8 | 118065 | 8932 | 17 | 0.854 | 33.9 |
| run2/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 6 | 79133 | 6212 | 22 | 0.8775 | 22.8 |
| run3/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 9 | 146835 | 7230 | 20 | 0.8147 | 29.7 |
| run3/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 10 | 150610 | 8678 | 21 | 0.9827 | 34.5 |
