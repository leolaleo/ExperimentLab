"""Run the whole analysis once, save every artifact, and write the memo.

Opening a dashboard tab or moving a slider never retrains a model; everything a
reader sees is produced here and saved. The run metadata records the input and
config hashes, package versions, the seed, split sizes, the feature list and the
chosen model settings so a reader can reproduce the exact numbers.
"""

from __future__ import annotations

import json
import platform
import hashlib
import joblib
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import charts, checks, data, models, policy, stats, synth, verify
from .config import REPORTS, load_plan
from .__init__ import __version__


def _jsonable(obj):
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, pd.DataFrame):
        return obj.to_dict(orient="records")
    return obj


def _versions() -> dict:
    import duckdb
    import scipy
    import sklearn
    import statsmodels
    import xgboost

    return {
        "python": platform.python_version(),
        "pandas": pd.__version__,
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "statsmodels": statsmodels.__version__,
        "sklearn": sklearn.__version__,
        "xgboost": xgboost.__version__,
        "duckdb": duckdb.__version__,
        "experimentlab": __version__,
    }


def prepare(raw, plan, source, csv=None):
    """Validate the snapshot before fitting. Keep the exact split for audit."""
    cohort = data.build_cohort(raw, plan, source, csv)
    check = checks.run_all(cohort.data, plan)
    if not check.integrity_ok or check.srm["flag"]:
        raise ValueError(" ".join(check.blocking_reasons + check.diagnostics))
    data.check_sql(raw, cohort)
    split = models.assign_split(cohort.data, plan)
    artifacts = output_dir(source) / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    cohort.data[["row_id"]].assign(split=split).to_parquet(artifacts / "split.parquet", index=False)
    return cohort, check, split


def output_dir(source):
    return REPORTS if source == "real" else REPORTS / "synthetic"


def _example(ev, scores, k):
    """Select an example by ranks, before inspecting its actual outcome."""
    ranks = {}
    ids = ev.row_id.to_numpy()
    ties = policy._tie_keys(ids)
    for name, values in scores.items():
        order = np.lexsort((ids, ties, -values))
        ranks[name] = np.argsort(order) + 1
    top_u = ranks["uplift"] <= k
    top_p = ranks["propensity"] <= k
    candidates = np.flatnonzero(top_u & ~top_p)
    summary = {"overlap": int((top_u & top_p).sum()), "example": None}
    if len(candidates):
        i = candidates[np.argmin(ranks["uplift"][candidates])]
        row = ev.iloc[i]
        summary["example"] = dict(
            uplift_rank=int(ranks["uplift"][i]),
            propensity_rank=int(ranks["propensity"][i]),
            uplift=float(scores["uplift"][i]),
            propensity=float(scores["propensity"][i]),
            channel=row.channel,
            recency=int(row.recency),
            arm=row.arm,
            purchased=int(row.conversion),
        )
    return summary


def evaluate(cohort, split, fits, plan):
    """Keep local model files and score each evaluation partition once."""
    artifacts = output_dir(cohort.manifest["source"]) / "artifacts"
    ev = cohort.data[split == "evaluation"].reset_index(drop=True)
    budgets, targeting = {}, {}
    for c, fit in fits.items():
        joblib.dump(fit, artifacts / f"model_{c}.joblib", compress=3)
        scores = models.score_frame(fit, ev)
        ev.assign(**scores).to_parquet(artifacts / f"eval_{c}.parquet", index=False)
        grid = policy.evaluate_grid(ev, scores, c, plan, plan.seed)
        budgets[c] = grid
        result = next(item.copy() for item in grid if item["q"] == plan.capacity)
        result.update(_example(ev, scores, result["k"]))
        two = ev[ev.arm.isin([c, "control"])]
        result["qini"] = models.qini_curve(
            fit.uplift.score(two), (two.arm == c).to_numpy(int), two.conversion.to_numpy(int)
        )
        result["response_metrics"] = models.response_metrics(fit.propensity.model, ev[ev.arm == c], plan)
        result["selection"] = fit.selection
        targeting[c] = result
    return targeting, budgets


def run(source="real", seed=None, csv=None):
    plan = load_plan(seed=seed)
    raw = data.load_raw(source, csv=csv, seed=plan.seed)
    cohort, check, split = prepare(raw, plan, source, csv)
    fits = {c: models.fit_campaign(cohort.data, split, c, plan) for c in ("A", "B")}
    experiment = stats.experiment_report(cohort.data, plan, plan.seed)
    targeting, budgets = evaluate(cohort, split, fits, plan)
    bench = verify.run_benchmark(cohort.data, plan, synth.generate)
    return assemble(cohort, check, split, plan, experiment, targeting, budgets, bench)


def assemble(cohort, report_checks, split, plan, experiment, targeting, budgets, bench):
    """The dashboard and both export formats share the same estimates."""
    source = cohort.manifest["source"]
    seed = plan.seed
    reports_dir = output_dir(source)
    figures_dir = reports_dir / "figures"
    arm_tbl = data.arm_summary(cohort).to_dict(orient="records")
    channel_tbl = data.channel_summary(cohort).to_dict(orient="records")
    denom = {
        "example": stats.denominator_example(),
        **{c: stats.denominator_on_real(cohort.data, c) for c in ("A", "B")},
    }
    primary, pl = plan.primary_campaign, plan["planning"]
    economics = policy.project(
        targeting[primary]["policies"]["uplift"],
        plan.capacity,
        pl["audience"],
        pl["cost_per_email"],
        pl["margin"],
    )
    membership = cohort.data[["row_id"]].assign(split=split)
    split_digest = hashlib.sha256(
        membership.to_csv(index=False, lineterminator="\n").encode()
    ).hexdigest()
    counts = (
        cohort.data.assign(split=split)
        .groupby(["split", "arm"], as_index=False)
        .agg(assigned=("row_id", "size"), buyers=("conversion", "sum"))
    )
    faults = bench.cases[bench.cases.kind == "faulty"]
    by_severity = faults.groupby(["fault", "severity"], as_index=False).agg(
        cases=("kind", "size"),
        allocation=("alloc_detected", "sum"),
        full=("full_detected", "sum"),
        changed=("naive_changed", "sum"),
    )
    settings = {name: models._classifier(name, seed).get_params() for name in ("logistic", "xgboost")}
    settings = {
        name: {
            k: v
            for k, v in values.items()
            if v is not None and not (isinstance(v, float) and not np.isfinite(v))
        }
        for name, values in settings.items()
    }
    settings.update(ridge_alpha=5.0, min_frequency=25, effect_weight=0.5)
    results = {
        "run": {
            "source": "Hillstrom (real)" if source == "real" else "Synthetic sample",
            "data_source": source,
            "seed": seed,
            "input_sha256": cohort.manifest["source_sha256"],
            "config_hash": plan.config_hash,
            "versions": _versions(),
            "split_sha256": split_digest,
            "settings": settings,
            "plan": plan.raw,
            "split_counts": counts.to_dict(orient="records"),
            "reproduce": f"python -m experimentlab run --source {source} --seed {seed}",
            "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "split_sizes": {k: int((split == k).sum()) for k in ("train", "validation", "evaluation")},
            "capacity": plan.capacity,
            "planning": dict(pl),
            "feature_list": plan.features,
            "primary_campaign": primary,
            "model_choices": {c: targeting[c]["selection"] for c in ("A", "B")},
        },
        "manifest": {k: v for k, v in cohort.manifest.items() if k != "row_meta"},
        "checks": report_checks.to_dict(),
        "experiment": experiment,
        "denominator": denom,
        "arm_summary": arm_tbl,
        "channel_summary": channel_tbl,
        "targeting": targeting,
        "budgets": budgets,
        "economics_default": economics,
        "verification": {
            "confusion": bench.confusion,
            "by_severity": by_severity.to_dict(orient="records"),
            "examples": faults[faults["repeat"] == 1].to_dict(orient="records"),
            "attribution": bench.attribution,
            "decision_impact": bench.decision_impact,
            "unresolved_note": bench.unresolved_note,
        },
    }
    results = _jsonable(results)

    figures = charts.all_figures(results, figures_dir)
    if source == "synthetic":
        figures = {
            name: file.replace("reports/", "reports/synthetic/") for name, file in figures.items()
        }
    counts.to_csv(reports_dir / "split_counts.csv", index=False)
    by_severity.to_csv(reports_dir / "verification_by_severity.csv", index=False)
    results["figures"] = figures
    bench.cases.to_csv(reports_dir / "verification_cases.csv", index=False)
    pd.DataFrame(arm_tbl).to_csv(reports_dir / "arm_summary.csv", index=False)

    (reports_dir / "results.json").write_text(
        json.dumps(results, indent=2, allow_nan=False), encoding="utf-8"
    )
    (reports_dir / "DECISION_MEMO.md").write_text(decision_memo(results), encoding="utf-8")
    (reports_dir / "RUN_SUMMARY.md").write_text(run_summary(results), encoding="utf-8")
    return results


# --------------------------------------------------------------------------- #
# Written outputs
# --------------------------------------------------------------------------- #
def decision_memo(r):
    run = r["run"]
    c = run["primary_campaign"]
    t = r["targeting"][c]
    p = t["policies"]
    pair = t["paired_uplift_vs_propensity"]
    lines = [
        "# Email campaign decision",
        "",
        f"**{run['source']}** · {r['manifest']['rows']:,} assignments",
        "",
    ]
    for name, effect in r["experiment"]["arms"].items():
        decision = r["experiment"]["decisions"][name]
        lo, hi = effect["conversion_ci_pp"]
        lines.append(
            f"- Campaign {name} vs no email recorded a {effect['conversion_diff_pp']:+.2f} "
            f"percentage point difference in purchases ({lo:+.2f} to {hi:+.2f} pp). "
            f"The Holm decision was {decision}."
        )
    lines += [
        "",
        "Each comparison uses the no-email group. Comparing A directly with B requires a separate test.",
        "",
        f"## Campaign {c} at {t['q']:.0%} capacity",
        "",
    ]
    for label, key in [
        ("Recent buyers", "recent_buyers"),
        ("Random", "random"),
        ("Purchase propensity", "propensity"),
        ("Uplift", "uplift"),
    ]:
        lines.append(
            f"- {label} estimated {p[key]['purchase_gain_per_eligible'] * 10000:+.1f} purchases per 10,000 eligible."
        )
    lines += [
        "",
        f"Uplift minus propensity was {pair['point'] * 10000:+.1f} per 10,000. "
        f"The paired interval runs from {pair['ci'][0] * 10000:+.1f} to {pair['ci'][1] * 10000:+.1f}. "
        + pair["verdict"],
        "",
        "The purchase estimates use a held-out split. Intervals hold the fitted models fixed. "
        "Sparse purchases make close rankings uncertain.",
        "",
        "Before changing the mailing policy, randomize fresh customers between the two strategies "
        "at equal capacity and compare purchases and contribution per eligible customer.",
    ]
    return "\n".join(lines) + "\n"


def run_summary(r: dict) -> str:
    conf = r["verification"]["confusion"]
    tgt = r["targeting"][r["run"]["primary_campaign"]]["policies"]

    def g(name):
        return tgt[name]["purchase_gain_per_eligible"] * 10000

    a = r["experiment"]["arms"]["A"]
    b = r["experiment"]["arms"]["B"]
    return f"""# ExperimentLab | Run summary

**{r["run"]["source"]}** · seed {r["run"]["seed"]} · {r["manifest"]["rows"]:,} assigned customers
Split: train {r["run"]["split_sizes"]["train"]:,} / validation {r["run"]["split_sizes"]["validation"]:,} / evaluation {r["run"]["split_sizes"]["evaluation"]:,}

## Did the emails work? (intention to treat)

| Campaign | Control rate | Email rate | Difference | Holm p | Decision |
| --- | ---: | ---: | ---: | ---: | --- |
| A · Mens | {a["conversion_rate"]["control"] * 100:.2f}% | {a["conversion_rate"]["arm"] * 100:.2f}% | {a["conversion_diff_pp"]:+.2f} pp | {a["holm"]["p_holm"]:.1e} | {r["experiment"]["decisions"]["A"]} |
| B · Womens | {b["conversion_rate"]["control"] * 100:.2f}% | {b["conversion_rate"]["arm"] * 100:.2f}% | {b["conversion_diff_pp"]:+.2f} pp | {b["holm"]["p_holm"]:.1e} | {r["experiment"]["decisions"]["B"]} |

## Who to email at {r["run"]["capacity"]:.0%} capacity (campaign {r["run"]["primary_campaign"]}, held-out, extra purchases / 10k)

| Policy | Estimated extra purchases / 10k |
| --- | ---: |
| Random | {g("random"):.1f} |
| Recent buyers first | {g("recent_buyers"):.1f} |
| Purchase propensity | {g("propensity"):.1f} |
| Uplift | {g("uplift"):.1f} |

Uplift minus propensity (paired {r["run"]["plan"]["inference"]["ci_level"]:.0%} interval): {r["targeting"][r["run"]["primary_campaign"]]["paired_uplift_vs_propensity"]["ci"][0] * 10000:+.1f} to {r["targeting"][r["run"]["primary_campaign"]]["paired_uplift_vs_propensity"]["ci"][1] * 10000:+.1f} per 10k. {r["targeting"][r["run"]["primary_campaign"]]["paired_uplift_vs_propensity"]["verdict"]}

## Can the checks catch a broken experiment?

Allocation-only check: {conf["allocation"]["faulty_detected"]} of {conf["n_faulty"]} faults detected, {conf["allocation"]["clean_flagged"]} false alarms on {conf["n_clean"]} clean controls.
Full checker: {conf["full"]["faulty_detected"]} of {conf["n_faulty"]} faults detected, {conf["full"]["clean_flagged"]} false alarms.

Model choices (A): propensity {r["run"]["model_choices"]["A"]["propensity_chosen"]}, uplift {r["run"]["model_choices"]["A"]["uplift_chosen"]}.

Faults were injected after the snapshot. Controls are independent simulations. Purchase decisions use both Holm-adjusted comparisons. Missing receipts use the sign of the estimated campaign A contribution at the planned contact share. An event absent from the original log can escape every check.
"""
