# Import settings

Use Get data → Text/CSV → Transform data. Use UTF-8, comma separators and the first row for headers. Parse numbers with the English (United States) locale.

| Table | Text | Whole numbers | Decimal numbers |
| --- | --- | --- | --- |
| arm_totals | arm | assigned, buyers, visitors | all rates and spending |
| campaign_contrasts | campaign, decision | | estimates, intervals and p-values |
| policy_by_budget | campaign, policy | selected, eligible | budget, gains, lower and upper bounds |
| verification_scenarios | checker | all counts | |
| verification_attribution | fault | all counts | |

Set run_id to text everywhere. Never create relationships on run_id. Use a single-select slicer on the existing budget column, formatted as a percentage.

## Numeric parameters

| Name | Start | End | Step | Default |
| --- | ---: | ---: | ---: | ---: |
| Audience | 1,000 | 1,000,000 | 1,000 | 10,000 |
| Cost per Email | 0 | 5 | 0.05 | 0.10 |
| Margin | 0 | 1 | 0.05 | 0.30 |

Use whole numbers for Audience and decimals for the other two. The generated measures should be named Audience Value, Cost per Email Value and Margin Value.
