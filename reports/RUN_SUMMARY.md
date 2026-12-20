# ExperimentLab | Run summary

**Hillstrom (real)** · seed 42 · 64,000 assigned customers
Split: train 31,956 / validation 12,904 / evaluation 19,140

## Did the emails work? (intention to treat)

| Campaign | Control rate | Email rate | Difference | Holm p | Decision |
| --- | ---: | ---: | ---: | ---: | --- |
| A · Mens | 0.57% | 1.25% | +0.68 pp | 3.0e-13 | increase |
| B · Womens | 0.57% | 0.88% | +0.31 pp | 1.6e-04 | increase |

## Who to email at 30% capacity (campaign A, held-out, extra purchases / 10k)

| Policy | Estimated extra purchases / 10k |
| --- | ---: |
| Random | 19.7 |
| Recent buyers first | 25.1 |
| Purchase propensity | 15.7 |
| Uplift | 21.9 |

Uplift minus propensity (paired 95% interval): -12.5 to +26.6 per 10k. The data do not clearly favor either ranking.

## Can the checks catch a broken experiment?

Allocation-only check: 15 of 100 faults detected, 0 false alarms on 100 clean controls.
Full checker: 100 of 100 faults detected, 0 false alarms.

Model choices (A): propensity xgboost, uplift t_learner.

Faults were injected after the snapshot. Controls are independent simulations. Purchase decisions use both Holm-adjusted comparisons. Missing receipts use the sign of the estimated campaign A contribution at the planned contact share. An event absent from the original log can escape every check.
