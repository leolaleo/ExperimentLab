"""Exploratory paired comparison at the original campaign A contact budget.

Run after the real analysis. Reuse the saved evaluation scores, keep both
rankings fixed and fill each mailing list from the same resampled customers.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from experimentlab.policy import _tie_keys


def compare(directory):
    report = json.loads((directory / "results.json").read_text(encoding="utf-8"))
    plan = report["run"]["plan"]
    data = pd.read_parquet(directory / "artifacts" / "eval_A.parquet")
    reference = report["targeting"]["A"]
    k, n = reference["k"], len(data)
    if n != reference["N"] or not data.row_id.is_unique:
        raise ValueError("Review the evaluation IDs and report before continuing.")

    ids = data.row_id.to_numpy()
    ties = _tie_keys(ids)
    orders = [np.lexsort((ids, ties, -data.uplift.to_numpy())),
              np.lexsort((ids, ties, data.recency.to_numpy()))]
    groups = data.arm.to_numpy()
    weights = np.where(groups == "A", 1., np.where(groups == "control", -1., 0.))
    outcomes = data[["conversion", "spend"]].to_numpy()
    contribution = outcomes * weights[:, None] / plan["assignment_probability"] / n
    strata = [np.flatnonzero(groups == name) for name in np.unique(groups)]
    sims = plan["inference"]["bootstrap_replicates"]
    rng = np.random.default_rng(plan["seed"])
    results = np.empty((sims + 1, 2, 2))
    for b in range(sims + 1):
        counts = np.ones(n, dtype=int)
        if b:
            sample = np.concatenate([rng.choice(g, len(g), replace=True) for g in strata])
            counts = np.bincount(sample, minlength=n)
        for j, order in enumerate(orders):
            # A customer sampled twice takes two slots, up to the exact quota.
            chosen = np.repeat(order, counts[order])[:k]
            results[b, j] = contribution[chosen].sum(axis=0)

    tail = (1 - plan["inference"]["ci_level"]) / 2
    quantiles = [tail, 1 - tail]
    for j, key in enumerate(["uplift", "recent_buyers"]):
        row = reference["policies"][key]
        for i, metric in enumerate(["purchase", "spend"]):
            np.testing.assert_allclose(results[0, j, i], row[f"{metric}_gain_per_eligible"], atol=1e-10)
            np.testing.assert_allclose(np.quantile(results[1:, j, i], quantiles),
                                       row[f"{metric}_ci"], atol=1e-10)
    delta = results[:, 0] - results[:, 1]
    # Both lists incur the same email costs. These cancel in the net difference.
    net = delta[:, 1] * plan["planning"]["audience"] * plan["planning"]["margin"]
    print(f"Exploratory comparison. Campaign A, {k:,} of {n:,} contacts, uplift minus recency.")
    for label, values in [("Purchases per 10,000", delta[:, 0] * 10000), ("Projected net USD", net)]:
        low, high = np.quantile(values[1:], quantiles)
        print(f"{label}   {values[0]:+.2f}   [{low:+.2f}, {high:+.2f}]")


if __name__ == "__main__":
    compare(Path(__file__).resolve().parents[1] / "reports")
