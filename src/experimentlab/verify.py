"""Break the experiment, then measure whether the checks catch it.

Every fault runs on an isolated copy; the original snapshot is immutable. A
checker receives only the corrupted analysis tables, the metric definition and
the trusted manifest. It never sees the scenario label, seed or file name.

Two checkers are compared:
  * allocation only: a sample-ratio test on the current arm proportions.
  * full: key uniqueness, membership reconciliation against the trusted snapshot,
    spend completeness and the denominator check.

The point of the benchmark is to show faults, such as an equal-share removal that
favours buyers in one arm, that keep the proportions looking fine and so slip
past the allocation check but are caught by membership reconciliation.
"""

from __future__ import annotations

import math
import hashlib
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats

from .config import Plan
from .stats import holm, two_proportion_test

FAULT_TYPES = ["drop_from_A", "duplicate_buyers", "visitor_filter", "spend_erased", "biased_removal"]


# --------------------------------------------------------------------------- #
# Fault injection (each returns an isolated, corrupted copy)
# --------------------------------------------------------------------------- #
def _ceil(frac: float, n: int) -> int:
    if not 0 <= frac <= 1:
        raise ValueError("Severity must be a fraction.")
    return math.ceil(frac * n)


def drop_from_A(df: pd.DataFrame, severity: float, rng) -> pd.DataFrame:
    a = df.index[df["arm"] == "A"].to_numpy()
    drop = rng.choice(a, _ceil(severity, len(a)), replace=False)
    return df.drop(index=drop).reset_index(drop=True)


def duplicate_buyers(df: pd.DataFrame, severity: float, rng) -> pd.DataFrame:
    buyers = df.index[df["conversion"] == 1].to_numpy()
    dup = rng.choice(buyers, _ceil(severity, len(buyers)), replace=False)
    return pd.concat([df, df.loc[dup]], ignore_index=True)


def visitor_filter(df: pd.DataFrame, severity: float, rng) -> pd.DataFrame:
    """Partial visitor-only bias: remove a fraction of non-visitors."""
    nonvis = df.index[df["visit"] == 0].to_numpy()
    drop = rng.choice(nonvis, _ceil(severity, len(nonvis)), replace=False)
    return df.drop(index=drop).reset_index(drop=True)


def spend_erased(df: pd.DataFrame, severity: float, rng) -> pd.DataFrame:
    out = df.copy()
    buyers = out.index[out["conversion"] == 1].to_numpy()
    erase = rng.choice(buyers, _ceil(severity, len(buyers)), replace=False)
    out.loc[erase, "spend"] = np.nan
    return out.reset_index(drop=True)


def biased_removal(df: pd.DataFrame, severity: float, rng) -> pd.DataFrame:
    """Remove the same share from every arm, but favour buyers in arm A.

    Proportions across arms stay close to equal thirds, so an allocation-only
    check passes, yet A's purchase rate is deflated.
    """
    out = df.copy()
    drop_idx = []
    for arm in ("A", "B", "control"):
        idx = out.index[out["arm"] == arm]
        n = _ceil(severity, len(idx))
        if arm == "A":
            buyers = out.index[(out["arm"] == "A") & (out["conversion"] == 1)].to_numpy()
            take = min(n, len(buyers))
            chosen = list(rng.choice(buyers, take, replace=False))
            rest = n - take
            if rest > 0:
                others = out.index[(out["arm"] == "A") & (out["conversion"] == 0)].to_numpy()
                chosen += list(rng.choice(others, rest, replace=False))
            drop_idx += chosen
        else:
            drop_idx += list(rng.choice(idx.to_numpy(), n, replace=False))
    return out.drop(index=drop_idx).reset_index(drop=True)


FAULTS = {
    "drop_from_A": drop_from_A,
    "duplicate_buyers": duplicate_buyers,
    "visitor_filter": visitor_filter,
    "spend_erased": spend_erased,
    "biased_removal": biased_removal,
}


# --------------------------------------------------------------------------- #
# Checkers (blind: no label, seed or file name)
# --------------------------------------------------------------------------- #
def allocation_checker(corrupt: pd.DataFrame, manifest: dict) -> dict:
    counts = corrupt["arm"].value_counts()
    observed = np.array([counts.get(a, 0) for a in ("A", "B", "control")], dtype=float)
    expected = np.full(3, observed.sum() / 3.0)
    _, p = stats.chisquare(observed, expected)
    flag = bool(p < manifest["srm_alpha"])
    return {
        "detected": flag,
        "reasons": (["allocation imbalance"] if flag else []),
        "attributed": ("allocation_drop" if flag else None),
    }


def full_checker(corrupt: pd.DataFrame, trusted_ids: set, manifest: dict) -> dict:
    reasons = allocation_checker(corrupt, manifest)["reasons"].copy()
    attributed = None

    # 1. Key uniqueness.
    if corrupt["row_id"].duplicated().any():
        reasons.append("duplicate row keys after join")
        attributed = "duplicate_buyers"

    # 2. Membership reconciliation against the trusted snapshot.
    present = set(corrupt["row_id"].unique())
    removed = trusted_ids - present
    if present - trusted_ids:
        reasons.append("Unrecognized assignment keys")
    original_arms = manifest["row_meta"]["arm"]
    if (corrupt["row_id"].map(original_arms) != corrupt["arm"]).any():
        reasons.append("Assignment differs from snapshot")
    if removed:
        reasons.append(f"{len(removed)} assigned customers missing from the snapshot")
        rem = pd.Index(sorted(removed))
        meta = manifest["row_meta"]
        arm_removed = meta.loc[rem, "arm"].value_counts(normalize=True)
        buyer_rate_removed = meta.loc[rem, "conversion"].mean()
        visit_rate_removed = meta.loc[rem, "visit"].mean()
        if attributed is None:
            if arm_removed.get("A", 0) > 0.6:
                # Removed rows concentrated in one arm.
                attributed = "drop_from_A"
            elif visit_rate_removed < 0.5 * manifest["overall_visit_rate"]:
                # Removed rows are disproportionately non-visitors.
                attributed = "visitor_filter"
            elif buyer_rate_removed > manifest["overall_buyer_rate"]:
                # Preferential loss of buyers across otherwise balanced arms.
                attributed = "biased_removal"

    # Missing receipts block the financial interpretation.
    buyers_zero = int(
        ((corrupt["conversion"] == 1) & ((corrupt["spend"] == 0) | corrupt["spend"].isna())).sum()
    )
    if buyers_zero > 0:
        reasons.append(f"{buyers_zero} buyers with erased spend")
        if attributed is None:
            attributed = "spend_erased"

    return {"detected": len(reasons) > 0, "reasons": reasons, "attributed": attributed}


# --------------------------------------------------------------------------- #
# Decision labelling
# --------------------------------------------------------------------------- #
def _decision(df, plan, spend=False):
    """Compute the naive A decision on exactly the rows that remain."""
    totals = df.groupby("arm").agg(n=("row_id", "size"), buyers=("conversion", "sum"))
    pvalues = {}
    n0, k0 = map(int, totals.loc["control"])
    for arm in ("A", "B"):
        n, k = map(int, totals.loc[arm])
        pvalues[arm] = two_proportion_test(k, n, k0, n0)["p_value"]
    test = holm(pvalues, float(plan["inference"]["family_alpha"]))["A"]
    difference = float(totals.loc["A", "buyers"] / totals.loc["A", "n"] - k0 / n0)
    if spend:
        # The naive comparison treats erased receipts as $0.
        means = df.spend.fillna(0).groupby(df.arm).mean()
        plan_cost = plan["planning"]
        contacts = math.floor(plan_cost["audience"] * plan.capacity)
        value = contacts * (
            (means["A"] - means["control"]) * plan_cost["margin"] - plan_cost["cost_per_email"]
        )
        decision = "positive" if value > 0 else "negative" if value < 0 else "zero"
        return decision, float(value), None
    direction = "increase" if difference > 0 else "decrease"
    return direction if test["reject"] else "inconclusive", difference * 100, test["reject"]


def decision_change(clean, corrupt, fault, plan):
    spend = fault == "spend_erased"
    before, v0, sig0 = _decision(clean, plan, spend)
    after, v1, sig1 = _decision(corrupt, plan, spend)
    return dict(
        clean=before,
        naive=after,
        changed=before != after,
        metric="Net contribution (USD)" if spend else "Purchase difference (pp)",
        original_value=v0,
        affected_value=v1,
        sign_reversal=v0 * v1 < 0,
        significance_change=sig0 != sig1,
    )


def scenario_seed(seed, fault, severity, repeat):
    key = f"{seed}:{fault}:{severity:.10f}:{repeat}"
    return int(hashlib.sha256(key.encode()).hexdigest()[:8], 16)


# Benchmark
# --------------------------------------------------------------------------- #
@dataclass
class BenchmarkResult:
    confusion: dict
    attribution: dict
    decision_impact: dict
    cases: pd.DataFrame
    unresolved_note: str


def _manifest(pristine: pd.DataFrame, plan: Plan) -> tuple[set, dict]:
    ids = set(pristine["row_id"].unique())
    meta = pristine.set_index("row_id")[["arm", "visit", "conversion"]]
    manifest = {
        "srm_alpha": float(plan["inference"]["srm_alpha"]),
        "rows": len(pristine),
        "overall_visit_rate": float(pristine["visit"].mean()),
        "overall_buyer_rate": float(pristine["conversion"].mean()),
        "row_meta": meta,
    }
    return ids, manifest


def run_benchmark(clean_real: pd.DataFrame, plan: Plan, synth_generate) -> BenchmarkResult:
    """100 faulty copies (5 types x 4 severities x 5 seeds) and 100 clean controls."""
    severities = list(plan["verification"]["fault_severities"])
    repeats, remainder = divmod(plan["verification"]["n_faulty"], len(FAULT_TYPES) * len(severities))
    if not repeats or remainder:
        raise ValueError("Use the same number of replicates per fault and severity.")
    seeds = range(1, repeats + 1)
    records = []

    # Faulty cases built from a copy of the clean real snapshot.
    base_ids, base_manifest = _manifest(clean_real, plan)
    for fault in FAULT_TYPES:
        for sev in severities:
            for sd in seeds:
                scenario = scenario_seed(plan.seed, fault, sev, sd)
                rng = np.random.default_rng(scenario)
                corrupt = FAULTS[fault](clean_real.copy(), sev, rng)
                alloc = allocation_checker(corrupt, base_manifest)
                full = full_checker(corrupt, base_ids, base_manifest)
                dec = decision_change(clean_real, corrupt, fault, plan)
                records.append(
                    {
                        "kind": "faulty",
                        "fault": fault,
                        "severity": sev,
                        "seed": scenario,
                        "repeat": sd,
                        "metric": dec["metric"],
                        "original_value": dec["original_value"],
                        "affected_value": dec["affected_value"],
                        "clean_decision": dec["clean"],
                        "naive_decision": dec["naive"],
                        "rows": len(corrupt),
                        "missing_spend": int(corrupt.spend.isna().sum()),
                        "reasons": " / ".join(full["reasons"]),
                        "alloc_detected": alloc["detected"],
                        "full_detected": full["detected"],
                        "attributed": full["attributed"],
                        "attribution_correct": full["attributed"] == fault,
                        "naive_changed": dec["changed"],
                        "sign_reversal": dec["sign_reversal"],
                        "significance_change": dec["significance_change"],
                    }
                )

    # Clean controls: independent synthetic random assignments, each its own manifest.
    for i in range(plan["verification"]["n_clean"]):
        clean = synth_generate(seed=10_000 + plan.seed + i)
        clean = clean.reset_index(drop=True)
        clean.insert(0, "row_id", range(len(clean)))
        seg_map = {
            plan.campaigns["A"]: "A",
            plan.campaigns["B"]: "B",
            plan.campaigns["control"]: "control",
        }
        clean["arm"] = clean["segment"].map(seg_map)
        ids, manifest = _manifest(clean, plan)
        alloc = allocation_checker(clean, manifest)
        full = full_checker(clean, ids, manifest)
        records.append(
            {
                "kind": "clean",
                "fault": None,
                "severity": None,
                "seed": 10_000 + plan.seed + i,
                "alloc_detected": alloc["detected"],
                "full_detected": full["detected"],
                "attributed": full["attributed"],
                "attribution_correct": None,
                "naive_changed": False,
                "sign_reversal": False,
                "significance_change": False,
            }
        )

    cases = pd.DataFrame(records)
    faulty = cases[cases["kind"] == "faulty"]
    clean = cases[cases["kind"] == "clean"]
    confusion = {
        "n_faulty": int(len(faulty)),
        "n_clean": int(len(clean)),
        "allocation": {
            "faulty_detected": int(faulty["alloc_detected"].sum()),
            "clean_flagged": int(clean["alloc_detected"].sum()),
        },
        "full": {
            "faulty_detected": int(faulty["full_detected"].sum()),
            "clean_flagged": int(clean["full_detected"].sum()),
        },
    }
    attribution = {
        f: {
            "detected": int(faulty[faulty["fault"] == f]["full_detected"].sum()),
            "correctly_attributed": int(faulty[faulty["fault"] == f]["attribution_correct"].sum()),
            "n": int((faulty["fault"] == f).sum()),
        }
        for f in FAULT_TYPES
    }
    decision_impact = {
        "faulty_with_changed_recommendation": int(faulty["naive_changed"].sum()),
        "sign_reversals": int(faulty["sign_reversal"].sum()),
        "significance_changes": int(faulty["significance_change"].sum()),
        "blocked_by_full_checker": int((faulty["naive_changed"] & faulty["full_detected"]).sum()),
        "changed_but_unblocked": int((faulty["naive_changed"] & ~faulty["full_detected"]).sum()),
    }
    note = (
        "A purchase "
        "that was never logged in either table passes every integrity test, "
        "reconciles against the manifest and still biases the result. Passing "
        "the checks does not prove completeness."
    )
    for key in ("allocation", "full"):
        confusion[key]["missed"] = confusion["n_faulty"] - confusion[key]["faulty_detected"]
        confusion[key]["clean_passed"] = confusion["n_clean"] - confusion[key]["clean_flagged"]
    return BenchmarkResult(confusion, attribution, decision_impact, cases, note)
