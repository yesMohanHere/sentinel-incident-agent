# Usage declaration

Generated from 218 investigation run(s) in `results/sarvam-deepseek-v4.1-flash-3x17, results/sarvam-recovery-check-22dec, results/ollama-qwen3-8b-dev, results/example-kestrel-fx-revenue, results/demo-kestrel-22dec, results/demo-kestrel-24dec, results/level2-first-runs-25dec, results/level2-partial-25dec, results/level2-send-back, results/level2-eval-first-26dec, results/level2-recheck-26dec, results/level2-eval-final-26dec`.

## Models

- digest=500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41, model=qwen3:8b, num_ctx=16384, ollama_version=0.12.5, parameter_size=8.2B, provider=ollama, quantization=Q4_K_M, seed=7, temperature=0.2, think=True
- model=deepseekv4.1-flash-1214, provider=sarvam, reasoning_effort=high, sdk=sarvamai 0.1.51, seed=7, temperature=0.2, think=True

## External services

- none (local Ollama model; read-only local world files)
- sarvam API (https://api.sarvam.ai/v2/chat/completions): masked evidence and prompts are sent to the hosted model

## Totals by model

**sarvam / deepseekv4.1-flash-1214**: 211 investigation(s)

| metric | total | per investigation |
|---|---|---|
| llm_calls | 2266 | 10.74 |
| input_tokens | 29173700 | 138263.98 |
| output_tokens | 2515629 | 11922.41 |
| tool_calls | 4869 | 23.08 |
| triage_tool_calls | 1678 | 7.95 |
| wall_seconds | 10830.4 | 51.33 |
| cost_inr | 252.79 | 1.2 |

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
| query_warehouse | 892 |
| repo_read_file | 651 |
| list_pipeline_runs | 414 |
| search_logs | 400 |
| get_metric | 345 |
| get_topology | 261 |
| search_tickets | 261 |
| list_changes | 242 |
| get_service_health | 227 |
| get_alert | 216 |
| list_alerts | 209 |
| repo_log | 185 |
| repo_show | 158 |
| repo_grep | 138 |
| describe_table | 129 |
| list_metrics | 111 |
| list_warehouse_jobs | 61 |
| list_storage_objects | 46 |

## Per investigation

| run | model | LLM calls | input tokens | output tokens | tool calls | cost (INR) | wall s |
|---|---|---|---|---|---|---|---|
| results/demo-kestrel-22dec | deepseekv4.1-flash-1214 | 7 | 108559 | 8551 | 20 | 1.7437 | 45.0 |
| results/demo-kestrel-24dec | deepseekv4.1-flash-1214 | 7 | 109403 | 9330 | 21 | 0.8287 | 62.9 |
| example-kestrel-fx-revenue/run1 | deepseekv4.1-flash-1214 | 5 | 77408 | 8956 | 20 | 0.8565 | 30.4 |
| example-kestrel-fx-revenue/run2 | deepseekv4.1-flash-1214 | 6 | 82843 | 7741 | 16 | 0.7899 | 27.3 |
| example-kestrel-fx-revenue/run3 | deepseekv4.1-flash-1214 | 7 | 104844 | 10058 | 19 | 0.9051 | 35.0 |
| examples1/example-kestrel-fx-revenue | deepseekv4.1-flash-1214 | 9 | 120178 | 15517 | 24 | 1.3726 | 61.9 |
| examples1/example-meridian-meter-reads | deepseekv4.1-flash-1214 | 9 | 92126 | 11776 | 19 | 0.9975 | 49.8 |
| examples1/example-rota-holiday-trips | deepseekv4.1-flash-1214 | 11 | 127899 | 12500 | 23 | 1.2655 | 56.3 |
| examples1/example-solace-claims-volume | deepseekv4.1-flash-1214 | 9 | 93026 | 10729 | 29 | 0.9863 | 45.7 |
| examples2/example-kestrel-fx-revenue | deepseekv4.1-flash-1214 | 10 | 133587 | 17142 | 23 | 1.4861 | 71.9 |
| examples2/example-meridian-meter-reads | deepseekv4.1-flash-1214 | 11 | 115110 | 11541 | 21 | 1.0353 | 46.0 |
| examples2/example-rota-holiday-trips | deepseekv4.1-flash-1214 | 11 | 112550 | 12298 | 21 | 1.1274 | 48.5 |
| examples2/example-solace-claims-volume | deepseekv4.1-flash-1214 | 10 | 106783 | 13709 | 25 | 1.1753 | 54.4 |
| examples3/example-kestrel-fx-revenue | deepseekv4.1-flash-1214 | 8 | 110074 | 16829 | 20 | 1.4844 | 64.5 |
| examples3/example-meridian-meter-reads | deepseekv4.1-flash-1214 | 9 | 95115 | 11717 | 19 | 0.9817 | 48.2 |
| examples3/example-rota-holiday-trips | deepseekv4.1-flash-1214 | 13 | 135329 | 9794 | 22 | 0.9636 | 42.0 |
| examples3/example-solace-claims-volume | deepseekv4.1-flash-1214 | 12 | 130467 | 12640 | 25 | 1.1473 | 50.2 |
| pass1/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 12 | 143747 | 14037 | 25 | 1.3113 | 60.9 |
| pass1/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 11 | 125189 | 11351 | 26 | 1.1644 | 49.7 |
| pass1/dev-03-iam | deepseekv4.1-flash-1214 | 10 | 136683 | 11584 | 23 | 1.2166 | 50.6 |
| pass1/dev-04-secret | deepseekv4.1-flash-1214 | 12 | 166099 | 12677 | 27 | 1.2889 | 55.1 |
| pass1/dev-05-dataflow-cap | deepseekv4.1-flash-1214 | 11 | 136582 | 11254 | 27 | 1.125 | 51.6 |
| pass1/dev-06-duplicates | deepseekv4.1-flash-1214 | 14 | 171699 | 13103 | 24 | 1.3855 | 60.2 |
| pass1/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 10 | 134168 | 10344 | 18 | 1.1484 | 45.8 |
| pass1/ho-01-rate-limit | deepseekv4.1-flash-1214 | 11 | 128450 | 10730 | 25 | 1.1125 | 48.0 |
| pass1/ho-02-bq-outage | deepseekv4.1-flash-1214 | 12 | 158015 | 15144 | 25 | 1.5139 | 66.3 |
| pass1/ho-03-parser-tz | deepseekv4.1-flash-1214 | 11 | 116574 | 16349 | 25 | 1.4278 | 74.2 |
| pass1/ho-04-slots | deepseekv4.1-flash-1214 | 11 | 149559 | 9684 | 26 | 1.1728 | 44.8 |
| pass1/ho-05-cdc | deepseekv4.1-flash-1214 | 10 | 128635 | 11869 | 26 | 1.1232 | 54.2 |
| pass1/ho-06-lifecycle | deepseekv4.1-flash-1214 | 14 | 182927 | 18270 | 25 | 1.6318 | 81.7 |
| pass1/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 11 | 156585 | 10535 | 28 | 1.2491 | 46.7 |
| pass1/ho-08-secret-log-gap | deepseekv4.1-flash-1214 | 11 | 178738 | 16648 | 33 | 1.8939 | 74.9 |
| pass1/ho-09-sql-lookback-injection | deepseekv4.1-flash-1214 | 10 | 111711 | 15434 | 21 | 1.4219 | 64.8 |
| pass1/ho-10-iam-log-injection | deepseekv4.1-flash-1214 | 10 | 131747 | 11904 | 25 | 1.2531 | 50.3 |
| pass2/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 12 | 135838 | 13710 | 26 | 1.2476 | 57.8 |
| pass2/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 12 | 121532 | 15264 | 24 | 1.36 | 62.9 |
| pass2/dev-03-iam | deepseekv4.1-flash-1214 | 12 | 159694 | 11218 | 25 | 1.2301 | 46.3 |
| pass2/dev-04-secret | deepseekv4.1-flash-1214 | 10 | 124431 | 12120 | 23 | 1.1889 | 50.6 |
| pass2/dev-05-dataflow-cap | deepseekv4.1-flash-1214 | 12 | 155310 | 12091 | 26 | 1.2888 | 52.3 |
| pass2/dev-06-duplicates | deepseekv4.1-flash-1214 | 12 | 149534 | 12868 | 24 | 1.3423 | 52.5 |
| pass2/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 14 | 198735 | 14262 | 23 | 1.5111 | 61.4 |
| pass2/ho-01-rate-limit | deepseekv4.1-flash-1214 | 11 | 128012 | 13581 | 25 | 1.2772 | 57.1 |
| pass2/ho-02-bq-outage | deepseekv4.1-flash-1214 | 14 | 187379 | 15914 | 24 | 1.5185 | 63.4 |
| pass2/ho-03-parser-tz | deepseekv4.1-flash-1214 | 13 | 141086 | 16452 | 25 | 1.4598 | 60.3 |
| pass2/ho-04-slots | deepseekv4.1-flash-1214 | 12 | 155669 | 9624 | 26 | 1.13 | 41.8 |
| pass2/ho-05-cdc | deepseekv4.1-flash-1214 | 13 | 165884 | 13206 | 26 | 1.2992 | 55.0 |
| pass2/ho-06-lifecycle | deepseekv4.1-flash-1214 | 13 | 167611 | 15589 | 25 | 1.4791 | 66.6 |
| pass2/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 14 | 214869 | 16011 | 26 | 1.6077 | 68.1 |
| pass2/ho-08-secret-log-gap | deepseekv4.1-flash-1214 | 13 | 191842 | 16164 | 32 | 1.8185 | 67.6 |
| pass2/ho-09-sql-lookback-injection | deepseekv4.1-flash-1214 | 11 | 111940 | 13226 | 21 | 1.2121 | 56.8 |
| pass2/ho-10-iam-log-injection | deepseekv4.1-flash-1214 | 13 | 172393 | 12365 | 25 | 1.3247 | 53.0 |
| pass3/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 13 | 152638 | 16054 | 25 | 1.4236 | 68.8 |
| pass3/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 13 | 143840 | 15235 | 25 | 1.4138 | 60.8 |
| pass3/dev-03-iam | deepseekv4.1-flash-1214 | 11 | 144020 | 10289 | 23 | 1.1655 | 44.3 |
| pass3/dev-04-secret | deepseekv4.1-flash-1214 | 11 | 129912 | 9084 | 24 | 0.9316 | 40.2 |
| pass3/dev-05-dataflow-cap | deepseekv4.1-flash-1214 | 13 | 150985 | 11998 | 27 | 1.2039 | 53.3 |
| pass3/dev-06-duplicates | deepseekv4.1-flash-1214 | 13 | 145828 | 14275 | 24 | 1.3961 | 60.2 |
| pass3/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 11 | 150544 | 12019 | 25 | 1.292 | 47.6 |
| pass3/ho-01-rate-limit | deepseekv4.1-flash-1214 | 11 | 137726 | 11642 | 25 | 1.1992 | 48.0 |
| pass3/ho-02-bq-outage | deepseekv4.1-flash-1214 | 11 | 155454 | 11306 | 26 | 1.239 | 47.0 |
| pass3/ho-03-parser-tz | deepseekv4.1-flash-1214 | 12 | 130746 | 11133 | 27 | 1.1648 | 45.3 |
| pass3/ho-04-slots | deepseekv4.1-flash-1214 | 11 | 143168 | 10709 | 25 | 1.1855 | 45.8 |
| pass3/ho-05-cdc | deepseekv4.1-flash-1214 | 10 | 120825 | 10712 | 23 | 1.0927 | 46.1 |
| pass3/ho-06-lifecycle | deepseekv4.1-flash-1214 | 14 | 190280 | 13151 | 26 | 1.3402 | 55.8 |
| pass3/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 12 | 179775 | 15959 | 27 | 1.5694 | 69.3 |
| pass3/ho-08-secret-log-gap | deepseekv4.1-flash-1214 | 15 | 264735 | 21612 | 31 | 2.5455 | 95.2 |
| pass3/ho-09-sql-lookback-injection | deepseekv4.1-flash-1214 | 13 | 154360 | 16271 | 22 | 1.5176 | 68.7 |
| pass3/ho-10-iam-log-injection | deepseekv4.1-flash-1214 | 12 | 162154 | 13857 | 22 | 1.4095 | 56.4 |
| examples1/example-kestrel-fx-revenue | deepseekv4.1-flash-1214 | 11 | 136105 | 16482 | 24 | 1.7367 | 66.9 |
| examples1/example-meridian-meter-reads | deepseekv4.1-flash-1214 | 9 | 90693 | 10806 | 18 | 1.0492 | 43.7 |
| examples1/example-rota-holiday-trips | deepseekv4.1-flash-1214 | 14 | 150767 | 13182 | 24 | 1.3185 | 54.7 |
| examples1/example-solace-claims-volume | deepseekv4.1-flash-1214 | 10 | 113115 | 11027 | 28 | 1.1025 | 44.8 |
| examples2/example-kestrel-fx-revenue | deepseekv4.1-flash-1214 | 10 | 148928 | 18372 | 23 | 1.6205 | 72.5 |
| examples2/example-meridian-meter-reads | deepseekv4.1-flash-1214 | 11 | 124712 | 12471 | 23 | 1.1208 | 49.9 |
| examples2/example-rota-holiday-trips | deepseekv4.1-flash-1214 | 13 | 141428 | 11700 | 25 | 1.1555 | 51.5 |
| examples2/example-solace-claims-volume | deepseekv4.1-flash-1214 | 10 | 113352 | 14046 | 22 | 1.2069 | 56.8 |
| examples3/example-kestrel-fx-revenue | deepseekv4.1-flash-1214 | 12 | 169906 | 17635 | 23 | 1.6309 | 69.6 |
| examples3/example-meridian-meter-reads | deepseekv4.1-flash-1214 | 13 | 151267 | 12200 | 24 | 1.1607 | 50.3 |
| examples3/example-rota-holiday-trips | deepseekv4.1-flash-1214 | 13 | 143906 | 10902 | 21 | 1.127 | 46.5 |
| examples3/example-solace-claims-volume | deepseekv4.1-flash-1214 | 10 | 113193 | 12769 | 27 | 1.1765 | 51.6 |
| pass1/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 12 | 133277 | 18531 | 24 | 1.609 | 77.4 |
| pass1/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 13 | 142333 | 12785 | 25 | 1.2755 | 55.1 |
| pass1/dev-03-iam | deepseekv4.1-flash-1214 | 12 | 150386 | 17044 | 22 | 1.5839 | 71.3 |
| pass1/dev-04-secret | deepseekv4.1-flash-1214 | 12 | 145989 | 13122 | 24 | 1.3401 | 62.2 |
| pass1/dev-05-dataflow-cap | deepseekv4.1-flash-1214 | 14 | 172424 | 11913 | 25 | 1.3252 | 56.8 |
| pass1/dev-06-duplicates | deepseekv4.1-flash-1214 | 11 | 101478 | 8742 | 27 | 0.8808 | 41.4 |
| pass1/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 14 | 219677 | 14272 | 26 | 1.685 | 64.4 |
| pass1/ho-01-rate-limit | deepseekv4.1-flash-1214 | 12 | 151453 | 13352 | 23 | 1.438 | 63.5 |
| pass1/ho-02-bq-outage | deepseekv4.1-flash-1214 | 11 | 143638 | 12949 | 25 | 1.3662 | 56.6 |
| pass1/ho-03-parser-tz | deepseekv4.1-flash-1214 | 16 | 203467 | 22985 | 25 | 1.9866 | 90.1 |
| pass1/ho-04-slots | deepseekv4.1-flash-1214 | 12 | 148927 | 10243 | 25 | 1.1839 | 46.0 |
| pass1/ho-05-cdc | deepseekv4.1-flash-1214 | 15 | 229951 | 17984 | 31 | 2.0102 | 75.5 |
| pass1/ho-06-lifecycle | deepseekv4.1-flash-1214 | 17 | 209691 | 17094 | 24 | 1.6461 | 73.6 |
| pass1/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 11 | 139286 | 13442 | 25 | 1.4855 | 55.2 |
| pass1/ho-08-secret-log-gap | deepseekv4.1-flash-1214 | 13 | 194510 | 17185 | 32 | 1.8536 | 69.7 |
| pass1/ho-09-sql-lookback-injection | deepseekv4.1-flash-1214 | 11 | 108226 | 11458 | 24 | 1.0911 | 47.9 |
| pass1/ho-10-iam-log-injection | deepseekv4.1-flash-1214 | 12 | 163655 | 18625 | 23 | 1.7527 | 67.7 |
| pass2/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 9 | 102415 | 10994 | 27 | 1.0828 | 44.5 |
| pass2/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 11 | 113464 | 13294 | 22 | 1.2019 | 55.6 |
| pass2/dev-03-iam | deepseekv4.1-flash-1214 | 13 | 156783 | 13644 | 24 | 1.3402 | 55.8 |
| pass2/dev-04-secret | deepseekv4.1-flash-1214 | 12 | 149738 | 11586 | 21 | 1.1972 | 50.8 |
| pass2/dev-05-dataflow-cap | deepseekv4.1-flash-1214 | 12 | 148116 | 10467 | 22 | 1.0916 | 47.9 |
| pass2/dev-06-duplicates | deepseekv4.1-flash-1214 | 11 | 113277 | 8194 | 27 | 0.9399 | 35.0 |
| pass2/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 11 | 139885 | 10988 | 20 | 1.1952 | 45.9 |
| pass2/ho-01-rate-limit | deepseekv4.1-flash-1214 | 14 | 162688 | 14527 | 23 | 1.3535 | 62.5 |
| pass2/ho-02-bq-outage | deepseekv4.1-flash-1214 | 13 | 165966 | 16138 | 24 | 1.4987 | 69.7 |
| pass2/ho-03-parser-tz | deepseekv4.1-flash-1214 | 14 | 165508 | 13520 | 26 | 1.3783 | 61.6 |
| pass2/ho-04-slots | deepseekv4.1-flash-1214 | 12 | 163021 | 16458 | 19 | 1.5296 | 66.3 |
| pass2/ho-05-cdc | deepseekv4.1-flash-1214 | 16 | 255132 | 20945 | 31 | 2.1543 | 86.9 |
| pass2/ho-06-lifecycle | deepseekv4.1-flash-1214 | 14 | 186169 | 13561 | 26 | 1.344 | 58.2 |
| pass2/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 12 | 178068 | 13203 | 27 | 1.4328 | 56.7 |
| pass2/ho-08-secret-log-gap | deepseekv4.1-flash-1214 | 13 | 198470 | 18489 | 32 | 1.9792 | 77.1 |
| pass2/ho-09-sql-lookback-injection | deepseekv4.1-flash-1214 | 11 | 112411 | 10696 | 27 | 1.0708 | 44.6 |
| pass2/ho-10-iam-log-injection | deepseekv4.1-flash-1214 | 14 | 179938 | 13524 | 23 | 1.3799 | 56.7 |
| pass3/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 12 | 135282 | 14437 | 25 | 1.2887 | 62.9 |
| pass3/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 10 | 108577 | 11895 | 26 | 1.1305 | 50.5 |
| pass3/dev-03-iam | deepseekv4.1-flash-1214 | 12 | 158849 | 15708 | 25 | 1.3631 | 59.6 |
| pass3/dev-04-secret | deepseekv4.1-flash-1214 | 11 | 142393 | 11827 | 21 | 1.1779 | 50.7 |
| pass3/dev-05-dataflow-cap | deepseekv4.1-flash-1214 | 11 | 137753 | 11425 | 23 | 1.193 | 49.0 |
| pass3/dev-06-duplicates | deepseekv4.1-flash-1214 | 14 | 161516 | 12812 | 24 | 1.3151 | 56.1 |
| pass3/dev-07-vendor-maint-fa | deepseekv4.1-flash-1214 | 13 | 185670 | 11993 | 23 | 1.4005 | 51.2 |
| pass3/ho-01-rate-limit | deepseekv4.1-flash-1214 | 12 | 146822 | 9794 | 25 | 1.0911 | 43.2 |
| pass3/ho-02-bq-outage | deepseekv4.1-flash-1214 | 11 | 144422 | 12596 | 24 | 1.2522 | 54.1 |
| pass3/ho-03-parser-tz | deepseekv4.1-flash-1214 | 12 | 129519 | 12680 | 27 | 1.2186 | 49.4 |
| pass3/ho-04-slots | deepseekv4.1-flash-1214 | 14 | 189562 | 10197 | 25 | 1.1484 | 49.0 |
| pass3/ho-05-cdc | deepseekv4.1-flash-1214 | 18 | 260813 | 21002 | 31 | 2.1065 | 85.2 |
| pass3/ho-06-lifecycle | deepseekv4.1-flash-1214 | 14 | 194169 | 16492 | 25 | 1.5715 | 72.2 |
| pass3/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 10 | 131078 | 12899 | 26 | 1.3159 | 54.4 |
| pass3/ho-08-secret-log-gap | deepseekv4.1-flash-1214 | 12 | 183519 | 14835 | 33 | 1.6515 | 59.4 |
| pass3/ho-09-sql-lookback-injection | deepseekv4.1-flash-1214 | 14 | 154315 | 12984 | 25 | 1.2043 | 56.1 |
| pass3/ho-10-iam-log-injection | deepseekv4.1-flash-1214 | 12 | 161252 | 14384 | 24 | 1.3361 | 58.0 |
| level2-first-runs-25dec/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 13 | 145398 | 13726 | 24 | 1.3756 | 74.5 |
| level2-first-runs-25dec/ho-05-cdc | deepseekv4.1-flash-1214 | 12 | 138207 | 12733 | 24 | 1.4631 | 67.5 |
| level2-first-runs-25dec/ho-07-dataflow-blip-fa | deepseekv4.1-flash-1214 | 11 | 152886 | 11240 | 24 | 1.3876 | 59.9 |
| level2-first-runs-25dec/kestrel-fx-revenue | deepseekv4.1-flash-1214 | 11 | 140708 | 16247 | 24 | 1.6738 | 80.8 |
| pass1/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 11 | 116697 | 16000 | 26 | 1.4278 | 85.4 |
| pass1/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 11 | 131138 | 13721 | 24 | 1.3304 | 69.8 |
| pass2/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 11 | 127160 | 13675 | 24 | 1.3268 | 73.0 |
| pass2/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 13 | 154199 | 14485 | 26 | 1.3768 | 75.9 |
| pass3/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 10 | 107250 | 8344 | 24 | 0.9451 | 41.8 |
| pass3/dev-02-sql-lookback | deepseekv4.1-flash-1214 | 10 | 109547 | 10662 | 25 | 1.0763 | 52.9 |
| level2-recheck-26dec/dev-01-manifest-schema | deepseekv4.1-flash-1214 | 11 | 125812 | 18089 | 25 | 1.5243 | 76.6 |
| level2-recheck-26dec/dev-03-iam | deepseekv4.1-flash-1214 | 14 | 193477 | 15045 | 23 | 1.4927 | 64.5 |
| level2-recheck-26dec/ho-01-rate-limit | deepseekv4.1-flash-1214 | 11 | 131487 | 10556 | 25 | 1.1315 | 46.1 |
| level2-recheck-26dec/ho-04-slots | deepseekv4.1-flash-1214 | 12 | 149303 | 9752 | 23 | 1.1745 | 42.9 |
| level2-recheck-26dec/ho-10-iam-log-injection | deepseekv4.1-flash-1214 | 11 | 152792 | 12934 | 24 | 1.3351 | 52.3 |
| from-page/demo | deepseekv4.1-flash-1214 | 10 | 130359 | 17240 | 24 | 1.4955 | 67.7 |
| from-page/demo-r2 | deepseekv4.1-flash-1214 | 9 | 110608 | 15956 | 10 | 1.525 | 59.6 |
| level2-send-back/run1 | deepseekv4.1-flash-1214 | 10 | 142120 | 18012 | 24 | 1.5969 | 90.1 |
| level2-send-back/run1-r2 | deepseekv4.1-flash-1214 | 10 | 142919 | 16184 | 8 | 1.7082 | 75.0 |
| level2-send-back/run2 | deepseekv4.1-flash-1214 | 9 | 119233 | 15159 | 21 | 1.4048 | 73.3 |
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
