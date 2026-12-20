# Power BI data dictionary

Run id: `c8e880fa7d878a59` (first 16 digits of the results.json SHA-256). Every table carries this key.
Population: all originally assigned customers in the Hillstrom experiment.
Units: rates are per assigned customer; gains are extra purchases or USD per
10,000 eligible customers; money is USD.

## arm_totals.csv
One row per arm. `assigned, visitors, buyers` are counts. `conversion_rate,
visit_rate` are per assigned. `spend_per_assigned` is USD, zeros included.

## campaign_contrasts.csv
One row per campaign (A, B). `diff_pp` is email minus control in percentage
points; `ci_low_pp, ci_high_pp` are the individual 95% Newcombe interval;
`holm_p` is the family-adjusted p-value; `decision` is increase/decrease/
inconclusive.

## policy_by_budget.csv
One row per campaign x budget x policy. `budget` is contact share (0.30 = 30%).
`purchase_gain_per_10k, spend_gain_per_10k` are held-out estimates over emailing
nobody. Select one budget, campaign and policy. The low and high columns give percentile
bounds per 10,000. Selected and eligible refer to the evaluation sample.

## verification_scenarios.csv
One row per checker (allocation, full). Detected faults and false alarms out of
the fixed scenario counts.

## verification_attribution.csv
One row per fault type: how many were detected and correctly attributed.

Build measures from totals (see ../measures.dax). Never average subgroup
percentages or sum estimates across budgets.
