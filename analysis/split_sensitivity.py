"""Repeat the full campaign A selection procedure on ten overlapping data splits."""
from pathlib import Path

import pandas as pd

from experimentlab import data, models, policy
from experimentlab.config import load_plan


def run_split(customers, seed):
    plan = load_plan(seed=seed)
    split = models.assign_split(customers, plan)
    fitted = models.fit_campaign(customers, split, "A", plan)
    ev = customers.loc[split == "evaluation"].reset_index(drop=True)
    scores = models.score_frame(fitted, ev)
    scores["recent_buyers"] = -ev.recency.to_numpy(float)

    n = len(ev)
    k = policy.budget_k(n, plan.capacity)
    observed = policy.contribution(
        ev.arm.to_numpy(), ev.conversion.to_numpy(float), "A", plan.assignment_probability
    )
    gains = {}
    for name, score in scores.items():
        mask = policy.select_top(score, ev.row_id.to_numpy(), k)
        gains[name] = 10000 * policy.gain_per_eligible(mask, observed)

    return {
        "seed": seed,
        "eligible": n,
        "contacts": k,
        "response_model": fitted.propensity_kind,
        "uplift_model": fitted.uplift_kind,
        **gains,
        "random": 10000 * (k / n) * observed.mean(),
        "uplift_minus_recency": gains["uplift"] - gains["recent_buyers"],
        "uplift_minus_propensity": gains["uplift"] - gains["propensity"],
    }


if __name__ == "__main__":
    customers = data.build_cohort(data.load_raw(), load_plan(), "real").data
    # Same source population throughout. The original seed remains the primary analysis.
    results = pd.DataFrame(run_split(customers, seed) for seed in range(42, 52))
    out = Path(__file__).resolve().parents[1] / "reports" / "split_sensitivity_A.csv"
    out.parent.mkdir(exist_ok=True)
    results.to_csv(out, index=False, float_format="%.8f")
    print("Extra buyers per 10,000 eligible at the planned budget, campaign A")
    print(results.round(2).to_string(index=False))
    print("The evaluation rows overlap across splits. This is a sensitivity check.")
