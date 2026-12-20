"""Generate the Power BI import tables from the saved run.

Run after `python -m experimentlab run`. Writes tidy aggregate CSVs to
powerbi/exports/ plus a data dictionary. No row-level data leaves here; every
table is a precomputed aggregate at a stated level of detail so Power BI filters
only select, never recompute. Measures are built from totals (see measures.dax).
"""

from __future__ import annotations

import json
import hashlib
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
EXPORTS = ROOT / "powerbi" / "exports"


def main() -> None:
    results = json.loads((REPORTS / "results.json").read_text(encoding="utf-8"))
    if results["run"]["data_source"] != "real":
        raise ValueError("This export is reserved for Hillstrom.")
    run_id = hashlib.sha256((REPORTS / "results.json").read_bytes()).hexdigest()[:16]
    EXPORTS.mkdir(parents=True, exist_ok=True)

    # 1. Arm totals.
    arms = pd.DataFrame(results["arm_summary"]).assign(run_id=run_id)
    arms.to_csv(EXPORTS / "arm_totals.csv", index=False)

    # 2. Campaign contrasts and intervals.
    rows = []
    for c in ("A", "B"):
        a = results["experiment"]["arms"][c]
        rows.append(
            {
                "campaign": c,
                "email_rate": a["conversion_rate"]["arm"],
                "control_rate": a["conversion_rate"]["control"],
                "diff_pp": a["conversion_diff_pp"],
                "ci_low_pp": a["conversion_ci_pp"][0],
                "ci_high_pp": a["conversion_ci_pp"][1],
                "holm_p": a["holm"]["p_holm"],
                "decision": results["experiment"]["decisions"][c],
                "extra_purchases_per_10k": a["extra_purchases_per_10k"],
                "spend_diff": a["spend_diff"]["point"],
                "run_id": run_id,
            }
        )
    pd.DataFrame(rows).to_csv(EXPORTS / "campaign_contrasts.csv", index=False)

    # Each row represents one policy estimate at a specific contact share.
    pbudget = []
    for c, grid in results["budgets"].items():
        for gridpoint in grid:
            for name in ("random", "recent_buyers", "propensity", "uplift"):
                item = gridpoint["policies"][name]
                pbudget.append(
                    {
                        "campaign": c,
                        "budget": gridpoint["q"],
                        "policy": name,
                        "selected": item["k"],
                        "eligible": gridpoint["N"],
                        "purchase_gain_per_10k": item["purchase_gain_per_eligible"] * 10000,
                        "spend_gain_per_10k": item["spend_gain_per_eligible"] * 10000,
                        "purchase_low": item["purchase_ci"][0] * 10000,
                        "purchase_high": item["purchase_ci"][1] * 10000,
                        "spend_low": item["spend_ci"][0] * 10000,
                        "spend_high": item["spend_ci"][1] * 10000,
                        "run_id": run_id,
                    }
                )
    pd.DataFrame(pbudget).to_csv(EXPORTS / "policy_by_budget.csv", index=False)

    # 4. Verification scenarios.
    conf = results["verification"]["confusion"]
    vrows = []
    for checker in ("allocation", "full"):
        vrows.append(
            {
                "checker": checker,
                "faults_detected": conf[checker]["faulty_detected"],
                "n_faulty": conf["n_faulty"],
                "false_alarms": conf[checker]["clean_flagged"],
                "n_clean": conf["n_clean"],
                "run_id": run_id,
            }
        )
    pd.DataFrame(vrows).to_csv(EXPORTS / "verification_scenarios.csv", index=False)
    attr = pd.DataFrame(
        [{"fault": f, **v, "run_id": run_id} for f, v in results["verification"]["attribution"].items()]
    )
    attr.to_csv(EXPORTS / "verification_attribution.csv", index=False)

    # 5. Data dictionary and run id marker.
    _write_dictionary(run_id)
    (EXPORTS / "run_id.txt").write_text(run_id)
    print(f"Wrote Power BI exports to {EXPORTS} (run_id {run_id}).")


def _write_dictionary(run_id: str) -> None:
    text = f"""# Power BI data dictionary

Run id: `{run_id}` (first 16 digits of the results.json SHA-256). Every table carries this key.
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
"""
    (EXPORTS / "DATA_DICTIONARY.md").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
