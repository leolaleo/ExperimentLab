"""Integrity, sample-ratio and balance checks.

These run before any outcome is interpreted. A failed integrity check blocks the
automated recommendation and surfaces the affected counts and the reason, rather
than silently dropping observations. A sample-ratio or balance flag is a
diagnostic that warrants investigation; it does not by itself prove a broken
experiment.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import stats

from .config import Plan


@dataclass
class CheckReport:
    integrity_ok: bool
    blocking_reasons: list[str] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)
    srm: dict | None = None
    balance: pd.DataFrame | None = None

    def to_dict(self) -> dict:
        return {
            "integrity_ok": bool(self.integrity_ok),
            "blocking_reasons": self.blocking_reasons,
            "diagnostics": self.diagnostics,
            "srm": self.srm,
            "balance": None if self.balance is None else self.balance.to_dict(orient="records"),
        }


def integrity(data: pd.DataFrame, plan: Plan) -> tuple[bool, list[str]]:
    """Hard checks that block a recommendation if they fail."""
    reasons: list[str] = []
    if data["row_id"].duplicated().any():
        n = int(data["row_id"].duplicated().sum())
        reasons.append(f"{n} duplicate row keys (join fan-out).")
    if data.row_id.isna().any() or not np.isfinite(data.spend.to_numpy(float)).all():
        reasons.append("Invalid row keys or spend.")
    if (data.conversion > data.visit).any():
        reasons.append("Purchase without a visit.")
    if set(data.arm.dropna()) != {"A", "B", "control"}:
        reasons.append("An assignment arm is absent or invalid.")
    valid_arms = {"A", "B", "control"}
    bad = set(data["arm"].unique()) - valid_arms
    if bad:
        reasons.append(f"Unexpected arms: {sorted(map(str, bad))}.")
    for col in ("visit", "conversion"):
        vals = set(pd.unique(data[col].dropna()))
        if not vals.issubset({0, 1}):
            reasons.append(f"{col} is not binary (found {sorted(vals)[:4]}).")
    if (data["spend"] < 0).any():
        reasons.append(f"{int((data['spend'] < 0).sum())} rows with negative spend.")
    miss = data[["visit", "conversion", "spend"]].isna().sum()
    if miss.any():
        reasons.append(f"Unresolved missing outcomes: {miss[miss > 0].to_dict()}.")
    # Contradiction: a purchase with zero spend, or spend without a purchase.
    buy_zero = int(((data["conversion"] == 1) & (data["spend"] == 0)).sum())
    spend_nobuy = int(((data["conversion"] == 0) & (data["spend"] > 0)).sum())
    if buy_zero:
        reasons.append(f"{buy_zero} purchases recorded with zero spend.")
    if spend_nobuy:
        reasons.append(f"{spend_nobuy} rows with spend but no recorded purchase.")
    return (len(reasons) == 0), reasons


def sample_ratio_mismatch(data: pd.DataFrame, plan: Plan) -> dict:
    """Chi-square goodness-of-fit of arm counts against equal thirds."""
    counts = data["arm"].value_counts()
    observed = np.array([counts.get(a, 0) for a in ("A", "B", "control")], dtype=float)
    expected = np.full(3, observed.sum() / 3.0)
    chi2, p = stats.chisquare(observed, expected)
    alpha = float(plan["inference"]["srm_alpha"])
    return {
        "observed": {a: int(c) for a, c in zip(("A", "B", "control"), observed)},
        "expected_each": float(expected[0]),
        "chi2": float(chi2),
        "p_value": float(p),
        "alpha": alpha,
        "flag": bool(p < alpha),
    }


def _smd(arm_vals: np.ndarray, ctl_vals: np.ndarray) -> float:
    """Standardized mean difference with a pooled standard deviation."""
    m1, m0 = arm_vals.mean(), ctl_vals.mean()
    v1, v0 = arm_vals.var(ddof=1), ctl_vals.var(ddof=1)
    pooled = np.sqrt((v1 + v0) / 2.0)
    if pooled == 0:
        return 0.0
    return float((m1 - m0) / pooled)


def balance(data: pd.DataFrame, plan: Plan) -> pd.DataFrame:
    """Absolute standardized differences for pre-campaign features vs control.

    Categorical features are expanded to indicator columns. A flag at 0.10 marks
    a feature for review; it does not prove failed randomization.
    """
    flag = float(plan["inference"]["smd_flag"])
    frame = data.copy()
    cols: list[str] = []
    for c in plan.numeric:
        cols.append(c)
    for c in plan.categorical:
        dummies = pd.get_dummies(frame[c], prefix=c)
        frame = pd.concat([frame, dummies], axis=1)
        cols.extend(dummies.columns)

    ctl = frame[frame["arm"] == "control"]
    rows = []
    for arm in ("A", "B"):
        sub = frame[frame["arm"] == arm]
        for col in cols:
            smd = abs(_smd(sub[col].to_numpy(float), ctl[col].to_numpy(float)))
            rows.append({"arm": arm, "feature": col, "abs_smd": round(smd, 4), "flag": smd > flag})
    out = pd.DataFrame(rows).sort_values("abs_smd", ascending=False).reset_index(drop=True)
    return out


def run_all(data: pd.DataFrame, plan: Plan) -> CheckReport:
    ok, reasons = integrity(data, plan)
    if not ok:
        return CheckReport(False, reasons)
    srm = sample_ratio_mismatch(data, plan)
    bal = balance(data, plan)
    diagnostics: list[str] = []
    if srm["flag"]:
        diagnostics.append(f"Sample ratio mismatch: chi-square p={srm['p_value']:.2e} < {srm['alpha']}.")
    flagged = bal[bal["flag"]]
    if len(flagged):
        worst = flagged.iloc[0]
        diagnostics.append(
            f"{len(flagged)} feature/arm pairs with |SMD|>{plan['inference']['smd_flag']} "
            f"(largest {worst['feature']} {worst['abs_smd']})."
        )
    return CheckReport(
        integrity_ok=ok,
        blocking_reasons=reasons,
        diagnostics=diagnostics,
        srm=srm,
        balance=bal,
    )
