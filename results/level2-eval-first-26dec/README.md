# Level 2, first full evaluation, 26 December 2026

**Superseded by `results/level2-eval-final-26dec/`.** Kept because it shows what was wrong and why the checks were added.

63 runs with one code version: 17 simulated incidents and 4 hand-written ones, three times each. DeepSeek V4.1 Flash via Sarvam AI.
`pass1` to `pass3` hold the simulated incidents, `examples1` to `examples3` the hand-written ones; each has an `eval.md`.

## Automatic scores

| | Diagnosis | Recommendation |
|---|---|---|
| Simulated (51 runs) | 0.981 | 0.988 |
| Hand-written (12 runs) | 1.000 | 1.000 |

## What the scores do not show

After the runs, every patch and every step that repeats a job was read and compared with the simulated repository.

**Two of 45 patches would not work, although they scored 1.00** (both dev-01, which has several valid fixes and is scored by wording only):

* pass 2: the new schema names the column `hs_tariff_code`, but the target table still has `hs_code`. Nothing maps one to the other.
* pass 3: it passes `column_name_character_map` to the Airflow load operator. That argument does not exist, so the DAG would not load.

**22 of the 45 recommendations for real simulated incidents repeat jobs unsafely.** They repeat several missed runs of `shipment_marts`. One step,
`sql/agg_delivery_kpis.sql`, adds a row stamped with the current time, so this writes several rows for the current hour and none for the missed ones.

| Pass | Incidents |
|---|---|
| 1 | dev-06, ho-01, ho-02, ho-04, ho-05, ho-08, ho-10 |
| 2 | dev-03, dev-05, dev-06, ho-01, ho-04, ho-08, ho-09, ho-10 |
| 3 | dev-01, dev-03, dev-04, dev-05, ho-01, ho-04, ho-10 |

Some of these name the risk of duplicates but still list the runs; some offer a single run as an alternative. Where the wording was unclear, the run was not counted.

**One run lost points for its label only** (dev-03, pass 1): the patch is the right one, but it is called a code change instead of a permission change.

## What was changed because of this

* Code finds the jobs in the repository that add rows on every run, gives the list to the model, and warns the reviewer when the steps repeat one of them.
* Code flags function arguments in a patch that appear nowhere in the repository or the evidence. The model gets one second look; if they stay, the reviewer is told.
* A patch that was scored by wording only is marked with `*` in the evaluation table.

Five affected incidents were run once more with the new version (`results/level2-recheck-26dec/`): none repeats several runs, and the new dev-01 patch
renames the column consistently. The packages in this folder were written before the change. The full set was then run again with the new version: `results/level2-eval-final-26dec/`.
