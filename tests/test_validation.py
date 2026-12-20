"""Independent arithmetic checks for the model comparison and fault suite."""

import json
import os

import joblib
import numpy as np
import pandas as pd
import pytest
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.proportion import confint_proportions_2indep, proportions_ztest

from experimentlab import data, models, policy, report, stats, synth, verify
from experimentlab.config import load_plan

PLAN = load_plan()
SOURCE = os.environ.get("EXPERIMENTLAB_SOURCE", "real")
REPORT = report.output_dir(SOURCE)


def test_two_arms_against_statsmodels():
    pvals = {}
    for arm, k, n in [("A", 267, 21307), ("B", 189, 21387)]:
        _, p = proportions_ztest([k, 122], [n, 21306])
        pvals[arm] = stats.two_proportion_test(k, n, 122, 21306)["p_value"]
        assert pvals[arm] == pytest.approx(p, rel=1e-9, abs=1e-20)
        independent = confint_proportions_2indep(k, n, 122, 21306, method="newcomb")
        np.testing.assert_allclose(stats.newcombe_diff_ci(k, n, 122, 21306), independent)
    expected = multipletests(list(pvals.values()), method="holm")[1]
    np.testing.assert_allclose([stats.holm(pvals)[a]["p_holm"] for a in pvals], expected, atol=1e-20)
    assert stats.two_proportion_test(1, 60, 0, 60)["test"] == "fisher_exact"


def test_bad_file_rejected(tmp_path):
    for content in (b"<html>denied</html>", b"recency,segment\n1,A\n"):
        f = tmp_path / "sample.csv"
        f.write_bytes(content)
        with pytest.raises(ValueError):
            data.load_raw(csv=f)


def test_duplicate_outcome_rejected():
    df = pd.DataFrame({"row_id": [1, 2]})
    with pytest.raises(pd.errors.MergeError):
        data.join_outcomes(df, pd.concat([df, df]))
    with pytest.raises(ValueError):
        data.join_outcomes(df, df.iloc[:1])


def test_changed_seed_controls_split():
    df = pd.DataFrame({"row_id": np.arange(1000)})
    other = load_plan(seed=133)
    assert other.config_hash != PLAN.config_hash
    assert not models.assign_split(df, PLAN).equals(models.assign_split(df, other))
    assert load_plan().seed == PLAN.seed


def test_early_stop_on_allocation_or_bad_outcomes():
    df = synth.generate(n=3000)
    df.loc[:1800, "segment"] = PLAN.campaigns["A"]
    with pytest.raises(ValueError, match="Sample ratio"):
        report.prepare(df, PLAN, "synthetic")
    df.loc[0, "spend"] = -1.0
    with pytest.raises(ValueError, match="negative"):
        report.prepare(df, PLAN, "synthetic")


def test_bootstrap_quota_matches_direct_selection():
    rng = np.random.default_rng(4)
    for _ in range(25):
        ids = np.arange(31)
        sample = rng.choice(ids, len(ids))
        counts = np.bincount(sample, minlength=len(ids))
        scores = rng.integers(0, 4, len(ids)).astype(float)
        order = np.lexsort((ids, policy._tie_keys(ids), -scores))
        y = rng.normal(size=len(ids))
        quotas = np.array([0, 1, 2, 9, 30, 31])
        expected = [y[sample][policy.select_top(scores[sample], sample, k)].sum() for k in quotas]
        actual = policy._prefix(counts, order, [y], quotas)[:, 0]
        np.testing.assert_allclose(actual, expected, atol=1e-12)
    assert policy.budget_k(100, 0.29) == 29
    with pytest.raises(ValueError):
        policy.budget_k(5, -0.1)


def test_qini_tie_and_origin():
    q = models.qini_curve(np.ones(4), np.array([1, 0, 1, 0]), np.array([1, 0, 1, 1]))
    assert q["fraction"] == [0, 1] and q["curve"] == [0, 1]
    assert q["qini_coefficient"] == 0 and q["auuc"] == 1


def test_simulation_consistency():
    for n in (0, 1, 10000):
        e = policy.campaign_economics(0.10, n, 0.0, 0.10, 0.30)
        assert e["incremental_spend"] == 0
    x, y = (policy.campaign_economics(0.10, 10000, 0.3, cost, 0.30) for cost in (0.10, 0.12))
    assert x["net_contribution"] - y["net_contribution"] == pytest.approx(60)


def test_fault_logic():
    df = data.build_cohort(synth.generate(n=6000), PLAN, "synthetic").data
    pristine = df.copy()
    rng = np.random.default_rng(45)
    for fn in verify.FAULTS.values():
        pd.testing.assert_frame_equal(fn(df, 0.0, rng), pristine)
    damaged = verify.visitor_filter(df, 0.03, rng)
    assert len(df) - len(damaged) == int(np.ceil(0.03 * (df.visit == 0).sum()))
    change = verify.decision_change(df, damaged, "visitor_filter", PLAN)
    rates = damaged.groupby("arm").conversion.mean()
    assert change["affected_value"] == pytest.approx(100 * (rates.A - rates.control))
    erased = verify.spend_erased(df, 0.1, rng)
    assert erased.spend.isna().sum() > 0
    assert verify.decision_change(df, erased, "spend_erased", PLAN)["metric"].endswith("(USD)")
    pd.testing.assert_frame_equal(df, pristine)


@pytest.mark.parametrize("campaign", ["A", "B"])
def test_saved_budget_grid(campaign):
    path = REPORT / "results.json"
    if not path.exists():
        pytest.skip("Generate a report first.")
    r = json.loads(path.read_text(encoding="utf-8"))
    grid = r["budgets"][campaign]
    assert len(grid) >= 21
    for row in grid:
        q, k, n = row["q"], row["k"], row["N"]
        p = row["policies"]
        assert k == policy.budget_k(n, q)
        assert p["random"]["purchase_gain_per_eligible"] == pytest.approx(
            k / n * row["full_contrast"]["purchase"]
        )
        for name in ("random", "recent_buyers", "propensity", "uplift"):
            assert p[name]["k"] == k
            if q in (0, 1):
                assert (
                    p[name]["purchase_gain_per_eligible"]
                    == p["all" if q else "none"]["purchase_gain_per_eligible"]
                )

@pytest.mark.parametrize("campaign", ["A", "B"])
def test_reloaded_models(campaign):
    art = REPORT / "artifacts"
    if not (art / f"model_{campaign}.joblib").is_file():
        pytest.skip("Run training to generate the local fitted model.")
    results = json.loads((REPORT / "results.json").read_text(encoding="utf-8"))
    grid = results["budgets"][campaign]
    model = joblib.load(art / f"model_{campaign}.joblib")
    ev = pd.read_parquet(art / f"eval_{campaign}.parquet")
    for name, pred in models.score_frame(model, ev).items():
        np.testing.assert_allclose(pred, ev[name], atol=1e-10)
        for item in grid:
            top = policy.select_top(pred, ev.row_id.to_numpy(), item["k"])
            ix = ev.loc[top]
            signed = ix.conversion * (
                (ix.arm == campaign).astype(int) - (ix.arm == "control").astype(int)
            )
            assert item["policies"][name]["purchase_gain_per_eligible"] == pytest.approx(
                3 * signed.sum() / len(ev)
            )
