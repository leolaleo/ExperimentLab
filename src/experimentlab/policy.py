"""What a targeting policy is worth, and the campaign economics.

The central number is the estimated additional purchases per 10,000 eligible
customers at a fixed contact budget. A policy that only finds likely buyers can
spend its budget on people who would have bought anyway, so ranking by estimated
response (uplift) is compared against ranking by purchase propensity.

Estimator (inverse-probability weighting over the original three-arm design):

    gain_per_eligible = mean over all held-out customers of
        s_i * Y_i * ( I[Z_i = campaign]/(1/3) - I[Z_i = control]/(1/3) )

Customers assigned the other email contribute zero to the contrast and stay in
the denominator. Reference: Stanford STATS 361 policy evaluation.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal

import numpy as np
import pandas as pd


# --------------------------------------------------------------------------- #
# Selection with a deterministic tie-break
# --------------------------------------------------------------------------- #
def _tie_keys(row_id: np.ndarray, salt: str = "experimentlab") -> np.ndarray:
    """A stable per-row key so ties never depend on input order."""
    return np.array(
        [int(hashlib.sha256(f"{salt}:{int(r)}".encode()).hexdigest()[:12], 16) for r in row_id],
        dtype=np.uint64,
    )


def select_top(scores: np.ndarray, row_id: np.ndarray, k: int) -> np.ndarray:
    """Boolean mask of the top-k by score, ties broken by the stable key."""
    scores = np.asarray(scores, dtype=float)
    if not 0 <= k <= len(scores) or not np.isfinite(scores).all():
        raise ValueError("Check the selection quota and scores.")
    order = np.lexsort((row_id, _tie_keys(row_id), -scores))
    mask = np.zeros(len(scores), dtype=bool)
    mask[order[:k]] = True
    return mask


def budget_k(n: int, q: float) -> int:
    if not 0 <= q <= 1 or n < 0:
        raise ValueError("The contact share must be between zero and one.")
    return int(Decimal(str(q)) * int(n))


# --------------------------------------------------------------------------- #
# IPW contribution vectors
# --------------------------------------------------------------------------- #
def contribution(arm: np.ndarray, y: np.ndarray, campaign: str, p_assign: float) -> np.ndarray:
    """Per-row IPW contribution Y_i*(I[Z=campaign] - I[Z=control])/p_assign."""
    is_campaign = (arm == campaign).astype(float)
    is_control = (arm == "control").astype(float)
    return y * (is_campaign - is_control) / p_assign


def gain_per_eligible(selected: np.ndarray, contrib: np.ndarray) -> float:
    """Policy value over emailing nobody, per eligible customer."""
    n = len(contrib)
    return float((selected.astype(float) * contrib).sum() / n)


# --------------------------------------------------------------------------- #
# Economics
# --------------------------------------------------------------------------- #
def campaign_economics(
    spend_gain_per_eligible: float,
    audience: int,
    contact_share: float,
    cost_per_email: float,
    margin: float,
) -> dict:
    if not 0 <= margin <= 1 or cost_per_email < 0 or int(audience) != audience:
        raise ValueError("Check the audience, margin and email cost.")
    contacts = budget_k(audience, contact_share)
    incremental_spend = audience * spend_gain_per_eligible
    contact_cost = contacts * cost_per_email
    net = margin * incremental_spend - contact_cost
    if contacts == 0:
        incremental_spend = 0.0
        break_even = None
        contact_cost = 0.0
        net = 0.0
    else:
        break_even = margin * incremental_spend / contacts
    return {
        "contacts": contacts,
        "incremental_spend": float(incremental_spend),
        "contact_cost": float(contact_cost),
        "net_contribution": float(net),
        "break_even_cost": None if break_even is None else float(break_even),
    }


# --------------------------------------------------------------------------- #
def project(row, q, audience, cost, margin):
    """Transform the spend estimate and both interval endpoints into net dollars."""
    args = audience, q, cost, margin
    result = campaign_economics(row["spend_gain_per_eligible"], *args)
    result["net_ci"] = [campaign_economics(v, *args)["net_contribution"] for v in row["spend_ci"]]
    return result


def _prefix(weights, order, outcomes, quotas):
    """Resampling can put several copies of the same customer at the cutoff."""
    w = weights[order]
    end = np.cumsum(w)
    last = np.searchsorted(end, quotas, side="left")
    out = []
    for y in outcomes:
        values = y[order]
        running = np.cumsum(w * values)
        # Subtract copies past the final rank to fill each quota exactly.
        out.append(running[last] - (end[last] - quotas) * values[last])
    return np.column_stack(out)


def evaluate_grid(eval_df, scores, campaign, plan, seed, shares=None):
    """Use the same arm-stratified bootstrap draws for all policies and quotas."""
    if campaign not in ("A", "B") or eval_df.empty or not eval_df.row_id.is_unique:
        raise ValueError("Expected one row per evaluation customer and campaign A or B.")
    n = len(eval_df)
    grid = sorted(set([i / 20 for i in range(21)] + [plan.capacity]) if shares is None else set(shares))
    quotas = np.array([budget_k(n, q) for q in grid])
    arm = eval_df.arm.to_numpy()
    rid = eval_df.row_id.to_numpy()
    tie = _tie_keys(rid)
    ranked = {**scores, "recent_buyers": -eval_df.recency.to_numpy(float)}
    orders = {}
    for label, values in ranked.items():
        v = np.asarray(values, dtype=float)
        if v.shape != (n,) or not np.isfinite(v).all():
            raise ValueError(f"Invalid scores for {label}.")
        orders[label] = np.lexsort((rid, tie, -v))
    outcomes = [
        contribution(arm, eval_df[c].to_numpy(float), campaign, plan.assignment_probability)
        for c in ("conversion", "spend")
    ]
    if not np.isfinite(outcomes).all():
        raise ValueError("Missing outcome.")
    strata = [np.flatnonzero(arm == a) for a in np.unique(arm)]
    reps = int(plan["inference"]["bootstrap_replicates"])
    rng = np.random.default_rng(seed)
    shape = (reps + 1, len(grid), 2)
    draws = {name: np.empty(shape) for name in [*orders, "all", "random", "none"]}
    draws["none"].fill(0)
    for b in range(reps + 1):
        if b == 0:
            counts = np.ones(n, dtype=int)
        else:
            idx = np.concatenate([rng.choice(ix, len(ix), replace=True) for ix in strata])
            counts = np.bincount(idx, minlength=n)
        full = np.array([(counts * y).sum() / n for y in outcomes])
        draws["all"][b] = full
        draws["random"][b] = quotas[:, None] / n * full
        for label, order in orders.items():
            draws[label][b] = _prefix(counts, order, outcomes, quotas) / n
            draws[label][b, quotas == n] = full

    tail = (1 - float(plan["inference"]["ci_level"])) / 2

    def interval(values):
        return np.quantile(values[1:], [tail, 1 - tail]).tolist()

    buyers = eval_df.conversion.to_numpy(int)
    results = []
    for j, (q, k) in enumerate(zip(grid, quotas)):
        policies = {}
        for name, estimates in draws.items():
            used = {"none": 0, "all": n}.get(name, int(k))
            nt = nc = None
            low = False
            if name != "random":
                chosen = orders[name][:used] if name in orders else np.arange(used)
                nt = int(buyers[chosen][arm[chosen] == campaign].sum())
                nc = int(buyers[chosen][arm[chosen] == "control"].sum())
                low = used > 0 and min(nt, nc) < plan["verification"]["low_evidence_min_buyers"]
            a, b = estimates[:, j, :].T
            policies[name] = dict(
                k=used,
                purchase_gain_per_eligible=float(a[0]),
                spend_gain_per_eligible=float(b[0]),
                purchase_ci=interval(a),
                spend_ci=interval(b),
                buyers_campaign=nt,
                buyers_control=nc,
                low_evidence=low,
            )
        paired = {"available": False}
        if "uplift" in draws and "propensity" in draws:
            diff = draws["uplift"][:, j, 0] - draws["propensity"][:, j, 0]
            lower, upper = interval(diff)
            uncertain = lower <= 0 <= upper
            low = any(policies[name]["low_evidence"] for name in ("uplift", "propensity"))
            if k == 0 or k == n:
                verdict = "Both rankings select the same customers."
            elif low:
                verdict = "Too few observed buyers to favor either ranking."
            elif uncertain:
                verdict = "The data do not clearly favor either ranking."
            elif q != plan.capacity:
                verdict = "Exploratory comparison outside the planned budget."
            else:
                verdict = (
                    "Uplift leads on this split."
                    if diff[0] > 0
                    else "Purchase propensity leads on this split."
                )
            paired = dict(
                available=True,
                point=float(diff[0]),
                ci=[lower, upper],
                includes_zero=uncertain,
                low_evidence=low,
                verdict=verdict,
                note="The same resampled customers enter both policies. Models stay fixed.",
            )
        results.append(
            dict(
                campaign=campaign,
                q=float(q),
                N=n,
                k=int(k),
                per_10k=10000,
                policies=policies,
                paired_uplift_vs_propensity=paired,
                full_contrast=dict(
                    purchase=float(draws["all"][0, j, 0]), spend=float(draws["all"][0, j, 1])
                ),
            )
        )
    return results


def evaluate_policies(eval_df, scores, campaign, plan, seed, q=None):
    return evaluate_grid(
        eval_df, scores, campaign, plan, seed, shares=[plan.capacity if q is None else q]
    )[0]


# Hand-check fixture (tests only)
# --------------------------------------------------------------------------- #
def hand_check_fixture() -> tuple[pd.DataFrame, np.ndarray, dict]:
    """Twelve customers, four per arm; a policy selects six (two from each arm).

    Selected A buyers spent $60 and $50. Of the two selected controls one spent
    $40 and one nothing. B outcomes have zero weight. Expected:
    3 extra purchases, $210 incremental spend, $62.40 net at 30% margin, $0.10/email.
    """
    rows = []
    # Selected (s=1): two per arm.
    rows += [
        dict(row_id=0, arm="A", conversion=1, spend=60.0, selected=1),
        dict(row_id=1, arm="A", conversion=1, spend=50.0, selected=1),
    ]
    rows += [
        dict(row_id=2, arm="control", conversion=1, spend=40.0, selected=1),
        dict(row_id=3, arm="control", conversion=0, spend=0.0, selected=1),
    ]
    rows += [
        dict(row_id=4, arm="B", conversion=1, spend=25.0, selected=1),
        dict(row_id=5, arm="B", conversion=0, spend=0.0, selected=1),
    ]
    # Unselected (s=0): two per arm, with arbitrary outcomes.
    rows += [
        dict(row_id=6, arm="A", conversion=1, spend=90.0, selected=0),
        dict(row_id=7, arm="A", conversion=0, spend=0.0, selected=0),
    ]
    rows += [
        dict(row_id=8, arm="control", conversion=1, spend=70.0, selected=0),
        dict(row_id=9, arm="control", conversion=1, spend=15.0, selected=0),
    ]
    rows += [
        dict(row_id=10, arm="B", conversion=1, spend=33.0, selected=0),
        dict(row_id=11, arm="B", conversion=0, spend=0.0, selected=0),
    ]
    df = pd.DataFrame(rows)
    selected = df["selected"].to_numpy(bool)
    expected = {"extra_purchases": 3.0, "incremental_spend": 210.0, "net_contribution": 62.40}
    return df, selected, expected


def fixture_estimate(df: pd.DataFrame, selected: np.ndarray, p_assign: float = 1 / 3) -> dict:
    """Run the IPW estimator on the fixture and compute the economics."""
    arm = df["arm"].to_numpy()
    cb = contribution(arm, df["conversion"].to_numpy(float), "A", p_assign)
    cs = contribution(arm, df["spend"].to_numpy(float), "A", p_assign)
    extra_purchases = (selected.astype(float) * cb).sum()  # raw sum over the 12
    incremental_spend = (selected.astype(float) * cs).sum()
    contacts = int(selected.sum())
    net = 0.30 * incremental_spend - contacts * 0.10
    return {
        "extra_purchases": float(extra_purchases),
        "incremental_spend": float(incremental_spend),
        "net_contribution": round(float(net), 2),
    }
