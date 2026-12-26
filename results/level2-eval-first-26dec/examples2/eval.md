| scenario | detection | domain | component | root_cause_terms | severity | grounded | extra | score | tokens in/out | tool calls | time |
|---|---|---|---|---|---|---|---|---|---|---|---|
| example-kestrel-fx-revenue | Y | Y | Y | Y | Y | Y |  | 1.00 | 148928/18372 | 23 | 72.5s |
| example-meridian-meter-reads | Y | Y | Y | Y | Y | Y |  | 1.00 | 124712/12471 | 23 | 49.9s |
| example-rota-holiday-trips | Y | Y | Y | Y | Y | Y |  | 1.00 | 141428/11700 | 25 | 51.5s |
| example-solace-claims-volume | Y | Y | Y | Y | Y | Y |  | 1.00 | 113352/14046 | 22 | 56.8s |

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
