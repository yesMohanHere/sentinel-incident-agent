| scenario | detection | domain | component | root_cause_terms | severity | grounded | extra | score | tokens in/out | tool calls | time |
|---|---|---|---|---|---|---|---|---|---|---|---|
| example-kestrel-fx-revenue | Y | Y | Y | Y | Y | Y |  | 1.00 | 120178/15517 | 24 | 61.9s |
| example-meridian-meter-reads | Y | Y | Y | Y | Y | Y |  | 1.00 | 92126/11776 | 19 | 49.8s |
| example-rota-holiday-trips | Y | Y | Y | Y | Y | Y |  | 1.00 | 127899/12500 | 23 | 56.3s |
| example-solace-claims-volume | Y | Y | Y | Y | Y | Y |  | 1.00 | 93026/10729 | 29 | 45.7s |

Mean score: **1.000** over 4 scenario(s).
- detection: 4/4
- domain: 4/4
- component: 4/4
- root_cause_terms: 4/4
- severity: 4/4
- grounded: 4/4

## Recommendation

| scenario | recommended | passed_checks | action | file | correct | score |
|---|---|---|---|---|---|---|
| example-kestrel-fx-revenue | code_change | Y | Y | Y | Y | 1.00 |
| example-meridian-meter-reads | config_change | Y | Y | Y | Y | 1.00 |
| example-rota-holiday-trips | wait | Y | Y | - | Y | 1.00 |
| example-solace-claims-volume | code_change | Y | Y | Y | Y | 1.00 |

Mean recommendation score: **1.000**.
