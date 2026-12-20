"""Statistical estimates for the experiment report.

Everything here answers one causal question: did an email change the purchase
rate for everyone originally assigned, compared with sending nothing. The
denominator is always the assigned population, zeros included.

Methods:
  * Two-sided two-proportion z-test, with a Fisher exact fallback when expected
    cell counts are small.
  * Holm adjustment across the two primary comparisons (A vs control, B vs
    control) at family level 0.05.
  * Newcombe (score, square-and-add) 95% intervals for the rate difference,
    labelled individual and unadjusted.
  * A customer-level bootstrap for the spend difference, non-buyers included.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from .config import Plan


# --------------------------------------------------------------------------- #
# Interval primitives
# --------------------------------------------------------------------------- #
def wilson_interval(k: int, n: int, level: float = 0.95) -> tuple[float, float]:
    """Wilson score interval for a single proportion."""
    if n == 0:
        return (0.0, 1.0)
    z = stats.norm.ppf(1 - (1 - level) / 2)
    p = k / n
    denom = 1 + z**2 / n
    center = (p + z**2 / (2 * n)) / denom
    half = (z / denom) * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2))
    return (max(0.0, center - half), min(1.0, center + half))


def newcombe_diff_ci(k1: int, n1: int, k0: int, n0: int, level: float = 0.95) -> tuple[float, float]:
    """Newcombe method 10 interval for the difference p1 - p0."""
    p1, p0 = k1 / n1, k0 / n0
    l1, u1 = wilson_interval(k1, n1, level)
    l0, u0 = wilson_interval(k0, n0, level)
    d = p1 - p0
    lower = d - np.sqrt((p1 - l1) ** 2 + (u0 - p0) ** 2)
    upper = d + np.sqrt((u1 - p1) ** 2 + (p0 - l0) ** 2)
    return (float(lower), float(upper))


def two_proportion_test(k1: int, n1: int, k0: int, n0: int) -> dict:
    """Two-sided test of p1 == p0. Uses a pooled z-test, or Fisher if sparse."""
    table = np.array([[k1, n1 - k1], [k0, n0 - k0]])
    row = table.sum(axis=1, keepdims=True)
    col = table.sum(axis=0, keepdims=True)
    expected = row @ col / table.sum()
    if (expected < 5).any():
        _, p = stats.fisher_exact(table, alternative="two-sided")
        return {"test": "fisher_exact", "p_value": float(p), "statistic": None}
    p_pool = (k1 + k0) / (n1 + n0)
    se = np.sqrt(p_pool * (1 - p_pool) * (1 / n1 + 1 / n0))
    if se == 0:
        return {"test": "two_proportion_z", "p_value": 1.0, "statistic": 0.0}
    z = (k1 / n1 - k0 / n0) / se
    p = 2 * stats.norm.sf(abs(z))
    return {"test": "two_proportion_z", "p_value": float(p), "statistic": float(z)}


def holm(pvalues: dict[str, float], alpha: float = 0.05) -> dict[str, dict]:
    """Holm step-down adjustment. Returns adjusted p-values and reject flags."""
    items = sorted(pvalues.items(), key=lambda kv: kv[1])
    m = len(items)
    out: dict[str, dict] = {}
    running = 0.0
    for rank, (name, p) in enumerate(items):
        adj = min(1.0, (m - rank) * p)
        running = max(running, adj)  # enforce monotonicity
        out[name] = {"p_raw": float(p), "p_holm": float(running), "reject": bool(running < alpha)}
    return out


# --------------------------------------------------------------------------- #
# Bootstrap for spend
# --------------------------------------------------------------------------- #
def bootstrap_spend_diff(
    spend_arm: np.ndarray,
    spend_ctl: np.ndarray,
    reps: int = 2000,
    level: float = 0.95,
    seed: int = 42,
) -> dict:
    """Difference in mean spend per assigned customer, customers resampled within arm."""
    rng = np.random.default_rng(seed)
    point = float(spend_arm.mean() - spend_ctl.mean())
    n1, n0 = len(spend_arm), len(spend_ctl)
    diffs = np.empty(reps)
    for b in range(reps):
        s1 = spend_arm[rng.integers(0, n1, n1)].mean()
        s0 = spend_ctl[rng.integers(0, n0, n0)].mean()
        diffs[b] = s1 - s0
    lo, hi = np.quantile(diffs, [(1 - level) / 2, 1 - (1 - level) / 2])
    return {"point": point, "ci": (float(lo), float(hi)), "reps": reps}


# --------------------------------------------------------------------------- #
# Intention-to-treat report
# --------------------------------------------------------------------------- #
def itt_arm(data: pd.DataFrame, arm: str, plan: Plan, seed: int) -> dict:
    """Effect of one email arm versus control on purchase, visit and spend."""
    level = float(plan["inference"]["ci_level"])
    reps = int(plan["inference"]["bootstrap_replicates"])
    treat = data[data["arm"] == arm]
    ctl = data[data["arm"] == "control"]
    k1, n1 = int(treat["conversion"].sum()), len(treat)
    k0, n0 = int(ctl["conversion"].sum()), len(ctl)
    p1, p0 = k1 / n1, k0 / n0

    test = two_proportion_test(k1, n1, k0, n0)
    ci = newcombe_diff_ci(k1, n1, k0, n0, level)
    v1, v0 = treat["visit"].mean(), ctl["visit"].mean()
    spend = bootstrap_spend_diff(
        treat["spend"].to_numpy(float), ctl["spend"].to_numpy(float), reps, level, seed
    )
    return {
        "arm": arm,
        "assigned": {"arm": n1, "control": n0},
        "buyers": {"arm": k1, "control": k0},
        "conversion_rate": {"arm": p1, "control": p0},
        "conversion_diff_pp": (p1 - p0) * 100,
        "extra_purchases_per_10k": (p1 - p0) * 10000,
        "conversion_ci_pp": (ci[0] * 100, ci[1] * 100),
        "test": test,
        "visit_rate": {"arm": float(v1), "control": float(v0)},
        "visit_diff_pp": float((v1 - v0) * 100),
        "spend_per_assigned": {
            "arm": float(treat["spend"].mean()),
            "control": float(ctl["spend"].mean()),
        },
        "spend_diff": spend,
    }


def experiment_report(data: pd.DataFrame, plan: Plan, seed: int) -> dict:
    """Both primary comparisons with a Holm adjustment across their two p-values."""
    alpha = float(plan["inference"]["family_alpha"])
    arms = {"A": itt_arm(data, "A", plan, seed), "B": itt_arm(data, "B", plan, seed)}
    pvals = {a: arms[a]["test"]["p_value"] for a in arms}
    adjusted = holm(pvals, alpha)
    for a in arms:
        arms[a]["holm"] = adjusted[a]

    def decision(a: str) -> str:
        res = arms[a]
        if not adjusted[a]["reject"]:
            return "inconclusive"
        return "increase" if res["conversion_diff_pp"] > 0 else "decrease"

    return {
        "arms": arms,
        "decisions": {a: decision(a) for a in arms},
        "family_alpha": alpha,
        "note": (
            "A versus control and B versus control are separate questions. "
            "A direct A versus B claim needs its own comparison."
        ),
    }


# --------------------------------------------------------------------------- #
# Teaching example: the denominator reversal
# --------------------------------------------------------------------------- #
def denominator_example() -> dict:
    """The constructed two-group case where the denominator flips the sign.

    Simulated teaching data. Buyer counts are fixed; only the denominator changes.
    """
    rows = [
        {"group": "No email", "assigned": 10000, "visited": 1000, "purchased": 100},
        {"group": "Email", "assigned": 10000, "visited": 2000, "purchased": 150},
    ]
    for r in rows:
        r["per_assigned"] = r["purchased"] / r["assigned"]
        r["per_visitor"] = r["purchased"] / r["visited"]
    diff_assigned = (rows[1]["per_assigned"] - rows[0]["per_assigned"]) * 100
    diff_visitor = (rows[1]["per_visitor"] - rows[0]["per_visitor"]) * 100
    return {
        "label": "Teaching example · simulated data",
        "rows": rows,
        "diff_assigned_pp": round(diff_assigned, 2),  # +0.50
        "diff_visitor_pp": round(diff_visitor, 2),  # -2.50
        "explanation": (
            "The email brought more people to the site. Counting visitors only "
            "changes who enters the comparison. For the campaign decision, count "
            "everyone originally assigned."
        ),
    }


def denominator_on_real(data: pd.DataFrame, arm: str = "A") -> dict:
    """Repeat the denominator check on the real arm versus control."""
    treat = data[data["arm"] == arm]
    ctl = data[data["arm"] == "control"]

    def rates(df):
        assigned = len(df)
        visitors = int(df["visit"].sum())
        buyers = int(df["conversion"].sum())
        return (
            assigned,
            visitors,
            buyers,
            buyers / assigned,
            (buyers / visitors if visitors else float("nan")),
        )

    ta, tv, tb, t_pa, t_pv = rates(treat)
    ca, cv, cb, c_pa, c_pv = rates(ctl)
    return {
        "arm": arm,
        "email": {
            "assigned": ta,
            "visited": tv,
            "purchased": tb,
            "per_assigned": t_pa,
            "per_visitor": t_pv,
        },
        "control": {
            "assigned": ca,
            "visited": cv,
            "purchased": cb,
            "per_assigned": c_pa,
            "per_visitor": c_pv,
        },
        "diff_assigned_pp": round((t_pa - c_pa) * 100, 4),
        "diff_visitor_pp": round((t_pv - c_pv) * 100, 4),
    }
