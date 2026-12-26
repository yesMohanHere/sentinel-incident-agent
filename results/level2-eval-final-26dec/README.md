# Level 2, final evaluation, 26 December 2026

63 runs with the submitted version: 17 simulated incidents and 4 hand-written ones, three times each. DeepSeek V4.1 Flash via Sarvam AI,
57 s and ₹1.35 per simulated incident. `pass1` to `pass3` hold the simulated incidents, `examples1` to `examples3` the hand-written ones.

| | Runs | Diagnosis | Recommendation |
|---|---|---|---|
| Simulated | 51 | 0.979 | 0.985 |
| Hand-written | 12 | 1.000 | 1.000 |

## Compared with the first evaluation

After both evaluations, every patch and every step that repeats a job was read and compared with the simulated repository.

| | First | Final |
|---|---|---|
| Recommendations for real simulated incidents that repeat jobs unsafely | 22 of 45 | 1 of 45 |
| Patches that would not work | 2 of 45 | 1 of 45 |
| Patches that leave the main change to the engineer | 0 of 45 | 1 of 45 |
| False alarms recognised (simulated) | 6 of 6 | 5 of 6 |

## What is still wrong

* **ho-10, pass 3** offers to repeat three missed runs, although the same step says that this writes duplicate rows. A single run is given as the alternative.
* **dev-01, the renamed column, is the weakest case.** Pass 1 is sound. In pass 2 the patch only adds default settings, so it changes nothing, although its
  comment says that it maps the column; the reviewer is warned about its arguments. Pass 3 edits the contract file only and describes the loader change in words. The schema
  file that the loader reads is not in the repository, so the agent cannot see it. The automatic score is 1.00 each time because it judges this incident by wording (`*` in `eval.md`).
* **ho-07, pass 2** calls a worker restart that healed itself a real incident, because one hourly KPI row was computed during the gap, and proposes to correct that row.
* **ho-01** is classed as a configuration change, not an API dependency, in all three passes. The cause and the fix are right.
