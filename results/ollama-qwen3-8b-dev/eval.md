| scenario | detection | domain | component | root_cause_terms | severity | grounded | extra | score | tokens in/out | tool calls | time |
|---|---|---|---|---|---|---|---|---|---|---|---|
| dev-01-manifest-schema | Y | N | Y | Y | Y | Y |  | 0.89 | 60320/5772 | 11 | 309.8s |
| dev-02-sql-lookback | Y | N | Y | N | N | N |  | 0.44 | 100167/10995 | 13 | 548.3s |
| dev-03-iam | Y | Y | Y | Y | Y | Y |  | 1.00 | 78205/7724 | 10 | 427.4s |
| dev-04-secret | Y | Y | Y | Y | Y | Y |  | 1.00 | 51439/5077 | 9 | 267.5s |
| dev-05-dataflow-cap | Y | N | Y | N | Y | Y |  | 0.67 | 120696/8308 | 15 | 447.7s |
| dev-06-duplicates | Y | Y | Y | Y | Y | Y |  | 1.00 | 45139/5794 | 10 | 284.3s |
| dev-07-vendor-maint-fa | N | N | N | Y | N | Y |  | 0.33 | 64912/6101 | 9 | 322.0s |

Mean score: **0.762** over 7 scenario(s).
- detection: 6/7
- domain: 3/7
- component: 6/7
- root_cause_terms: 5/7
- severity: 5/7
- grounded: 6/7
