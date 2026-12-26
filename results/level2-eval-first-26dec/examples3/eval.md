| scenario | detection | domain | component | root_cause_terms | severity | grounded | extra | score | tokens in/out | tool calls | time |
|---|---|---|---|---|---|---|---|---|---|---|---|
| example-kestrel-fx-revenue | Y | Y | Y | Y | Y | Y |  | 1.00 | 169906/17635 | 23 | 69.6s |
| example-meridian-meter-reads | Y | Y | Y | Y | Y | Y |  | 1.00 | 151267/12200 | 24 | 50.3s |
| example-rota-holiday-trips | Y | Y | Y | Y | Y | Y |  | 1.00 | 143906/10902 | 21 | 46.5s |
| example-solace-claims-volume | Y | Y | Y | Y | Y | Y |  | 1.00 | 113193/12769 | 27 | 51.6s |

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
