# Recovery check (22 December 2026)

Nine runs made after the three-pass evaluation in `../sarvam-deepseek-v4.1-flash-3x17/`, to test two changes: the `detection.outcome`
field with its verdict rule, and the stricter card-number mask. DeepSeek V4.1 Flash via Sarvam AI, same settings.

| Scenario | Runs | Verdict before | Verdict now |
|---|---|---|---|
| ho-07 worker restart, self-healed (false alarm) | 3 | 0/3 | 2/3 |
| dev-07 announced vendor maintenance (false alarm) | 3 | 3/3 | 3/3 |
| ho-02 BigQuery degradation (real) | 1 | 3/3 | 1/1 |
| ho-05 Datastream stalled after maintenance (real) | 1 | 3/3 | 1/1 |
| dev-06 vendor duplicates (real) | 1 | 3/3 | 1/1 |

In `run1`, ho-07 is still called a real incident: the agent found that the 15:00 KPI row was computed during the gap and not
recomputed by the time of the investigation, and counted that as lasting harm. The scenario's expected answer is "false alarm".
The rule was not tuned further to change this.

The other 12 scenarios have not been rerun with these changes.
