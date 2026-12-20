"""Unit and scenario tests for ExperimentLab.

The model-fitting tests run on a small synthetic cohort so they stay fast. The
real-data load test is skipped when the dataset is not available offline.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from experimentlab import checks, data, models, policy, stats, synth, verify
from experimentlab.config import HILLSTROM_FIELDS, load_plan

PLAN = load_plan()


def _cohort(n=4000, seed=42, **kw):
    frame = synth.generate(n=n, seed=seed, **kw)
    return data.build_cohort(frame, PLAN, source="synthetic")


@pytest.fixture(scope="module")
def cohort():
    return _cohort(6000)


# --------------------------------------------------------------------------- #
# Loading and integrity
# --------------------------------------------------------------------------- #
def test_synthetic_load_offline():
    frame = data.load_raw("synthetic", seed=1)
    assert list(frame.columns) == HILLSTROM_FIELDS
    assert set(frame["segment"].unique()) == {"Mens E-Mail", "Womens E-Mail", "No E-Mail"}


def test_real_load_shape_if_available():
    if not data.CACHE.is_file():
        pytest.skip("The reference file is not cached.")
    frame = data.load_raw("real")
    assert len(frame) == 64000
    assert list(frame.columns) == HILLSTROM_FIELDS
    assert set(frame["segment"].unique()) == {"Mens E-Mail", "Womens E-Mail", "No E-Mail"}


def test_duplicate_key_fails_join(cohort):
    bad = cohort.data.copy()
    bad = pd.concat([bad, bad.iloc[[0]]], ignore_index=True)  # duplicate a key
    ok, reasons = checks.integrity(bad, PLAN)
    assert not ok and any("duplicate" in r.lower() for r in reasons)


def test_equal_profiles_different_keys_survive(cohort):
    twin = cohort.data.iloc[[0]].copy()
    twin["row_id"] = cohort.data["row_id"].max() + 1  # same profile, new key
    frame = pd.concat([cohort.data, twin], ignore_index=True)
    ok, _ = checks.integrity(frame, PLAN)
    assert ok


def test_srm_and_balance_clean(cohort):
    rep = checks.run_all(cohort.data, PLAN)
    assert rep.integrity_ok
    assert not rep.srm["flag"]


# --------------------------------------------------------------------------- #
# Denominator reversal
# --------------------------------------------------------------------------- #
def test_denominator_example_reverses():
    ex = stats.denominator_example()
    assert ex["diff_assigned_pp"] == 0.50
    assert ex["diff_visitor_pp"] == -2.50
    # Buyer counts are fixed across the two denominators.
    assert [r["purchased"] for r in ex["rows"]] == [100, 150]


# --------------------------------------------------------------------------- #
# Policy arithmetic and budget edges
# --------------------------------------------------------------------------- #
def test_hand_check_fixture_exact():
    df, sel, exp = policy.hand_check_fixture()
    got = policy.fixture_estimate(df, sel)
    assert got == pytest.approx(exp, abs=1e-9)


def test_b_outcomes_do_not_change_a_estimate():
    df, sel, exp = policy.hand_check_fixture()
    df2 = df.copy()
    df2.loc[df2["arm"] == "B", "conversion"] = 1
    df2.loc[df2["arm"] == "B", "spend"] = 999.0
    assert policy.fixture_estimate(df2, sel) == pytest.approx(exp, abs=1e-9)


def test_budget_and_ties(cohort):
    ev = cohort.data.reset_index(drop=True)
    N = len(ev)
    k = policy.budget_k(N, 0.30)
    scores = np.zeros(N)  # all tied
    mask = policy.select_top(scores, ev["row_id"].to_numpy(), k)
    assert mask.sum() == k
    # Ties resolve independently of input order.
    perm = np.random.default_rng(0).permutation(N)
    mask2 = policy.select_top(scores[perm], ev["row_id"].to_numpy()[perm], k)
    chosen1 = set(ev["row_id"].to_numpy()[mask])
    chosen2 = set(ev["row_id"].to_numpy()[perm][mask2])
    assert chosen1 == chosen2


def test_none_zero_and_full_contrast(cohort):
    ev = cohort.data.reset_index(drop=True)
    contrib = policy.contribution(
        ev["arm"].to_numpy(), ev["conversion"].to_numpy(float), "A", PLAN.assignment_probability
    )
    assert policy.gain_per_eligible(np.zeros(len(ev), bool), contrib) == 0.0
    full = policy.gain_per_eligible(np.ones(len(ev), bool), contrib)
    assert full == pytest.approx(contrib.sum() / len(ev))


def test_all_methods_select_same_count(cohort):
    ev = cohort.data.reset_index(drop=True)
    scores = {
        "propensity": np.random.default_rng(1).random(len(ev)),
        "uplift": np.random.default_rng(2).random(len(ev)),
    }
    res = policy.evaluate_policies(ev, scores, "A", PLAN, seed=42)
    k = res["k"]
    for name in ("propensity", "uplift", "recent_buyers", "random"):
        assert res["policies"][name]["k"] == k


def test_economics_zero_contacts():
    econ = policy.campaign_economics(
        0.01, audience=10000, contact_share=0.0, cost_per_email=0.1, margin=0.3
    )
    assert econ["contacts"] == 0
    assert econ["contact_cost"] == 0.0 and econ["net_contribution"] == 0.0
    assert econ["break_even_cost"] is None


# --------------------------------------------------------------------------- #
# Leakage
# --------------------------------------------------------------------------- #
def test_changing_eval_outcomes_does_not_leak(cohort):
    d = cohort.data.copy()
    split = models.assign_split(d, PLAN)
    d = d.assign(split=split.values)
    fit = models.fit_campaign(d, split, "A", PLAN)
    ev = d[d["split"] == "evaluation"].reset_index(drop=True)
    base_scores = models.score_frame(fit, ev)

    # Flip every evaluation outcome; train/validation rows are untouched.
    d2 = cohort.data.copy()
    is_eval = (split == "evaluation").values
    d2.loc[is_eval, "conversion"] = 1 - d2.loc[is_eval, "conversion"]
    d2.loc[is_eval, "spend"] = d2.loc[is_eval, "spend"] + 123.0
    split2 = models.assign_split(d2, PLAN)
    d2 = d2.assign(split=split2.values)
    fit2 = models.fit_campaign(d2, split2, "A", PLAN)
    ev2 = d2[d2["split"] == "evaluation"].reset_index(drop=True)
    scores2 = models.score_frame(fit2, ev2)

    # Split membership is a function of row_id only.
    assert split.equals(split2)
    # Fitted scores and the selection are unchanged by eval-only outcome changes.
    np.testing.assert_allclose(base_scores["propensity"], scores2["propensity"], atol=1e-12)
    np.testing.assert_allclose(base_scores["uplift"], scores2["uplift"], atol=1e-12)
    assert fit.selection == fit2.selection


# --------------------------------------------------------------------------- #
# Effects: known direction and a null
# --------------------------------------------------------------------------- #
def test_known_positive_effect_recovered():
    coh = _cohort(12000, seed=7, conversion_lift=0.03, visit_lift=0.08)
    d = coh.data
    t = models.fit_t_learner(d, "A", PLAN)
    x = models.fit_x_learner(d, "A", PLAN)
    assert t.score(d).mean() > 0
    assert x.score(d).mean() > 0


def test_null_effect_is_small():
    coh = _cohort(12000, seed=9, conversion_lift=0.0, visit_lift=0.0, spend_lift=0.0)
    d = coh.data
    rep = stats.experiment_report(d, PLAN, seed=9)
    # Under a true null the Holm-adjusted test should usually be inconclusive.
    assert rep["decisions"]["A"] == "inconclusive"


# --------------------------------------------------------------------------- #
# Verification confusion matrix
# --------------------------------------------------------------------------- #
def test_verification_confusion():
    clean_real = _cohort(12000, seed=3).data
    res = verify.run_benchmark(clean_real, PLAN, lambda seed: synth.generate(n=6000, seed=seed))
    conf = res.confusion
    # The full checker is strictly stronger than the allocation-only check.
    assert conf["full"]["faulty_detected"] >= conf["allocation"]["faulty_detected"]
    assert conf["full"]["faulty_detected"] == conf["n_faulty"]
    assert conf["full"]["clean_flagged"] <= 2  # allow rare chance SRM false alarm
    # biased_removal must escape the allocation check in at least some cases.
    cases = res.cases
    biased = cases[cases["fault"] == "biased_removal"]
    assert (biased["full_detected"] & ~biased["alloc_detected"]).any()
