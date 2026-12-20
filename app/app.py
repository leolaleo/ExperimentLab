"""Review a saved experiment. Training and simulation run outside Streamlit."""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "app")]

from experimentlab.policy import project
from experimentlab.config import REPORTS
from presentation import cover, footer, header, note, table, title
from dashboard import show_dashboard

st.set_page_config(page_title="ExperimentLab | Email study", layout="wide", initial_sidebar_state="collapsed")
RED, PAPER, GREY = "#ff593e", "#f0ece3", "#838380"

source = os.getenv("EXPERIMENTLAB_SOURCE", "real")
if source not in ("real", "synthetic"):
    st.error("Choose real or synthetic.")
    st.stop()
folder = REPORTS / ("synthetic" if source == "synthetic" else "")
RESULTS = folder / "results.json"
if not RESULTS.is_file():
    st.info("Run the analysis once, then refresh.")
    st.code(f"python -m experimentlab run --source {source}")
    st.stop()

R = json.loads(RESULTS.read_text(encoding="utf-8"))
if R["run"]["data_source"] != source or "budgets" not in R:
    st.error("Regenerate the report with this version of ExperimentLab.")
    st.stop()
meta = R["run"]
level = meta["plan"]["inference"]["ci_level"]
CAMPAIGN_LABEL = {"A": "A / Men's merchandise", "B": "B / Women's merchandise"}


def cards(pairs):
    for column, (title, value) in zip(st.columns(len(pairs)), pairs):
        column.metric(title, value)


def download(rows, name):
    st.download_button(
        "Download " + name,
        pd.DataFrame(rows).to_csv(index=False).encode(),
        f"{source}_{name}.csv",
        "text/csv",
    )


def bounds(values, factor=1):
    return " to ".join(f"{v * factor:+,.2f}" for v in values)


def pct(x, d=2):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.{d}f}%"


def plot(fig, h=300):
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=h,
        margin=dict(l=8, r=30, t=10, b=8),
        font=dict(color="#cdc9c3", family="Arial", size=13),
        legend=dict(orientation="h", y=-0.2),
    )
    fig.update_yaxes(gridcolor="#2e2d2b")
    fig.update_xaxes(showgrid=False)
    st.plotly_chart(fig, width="stretch", theme=None, config={"displayModeBar": False})


section = header()
if source == "synthetic":
    st.warning("Simulated customers and outcomes throughout this dashboard.")

headings = {
    "Experiment": ("02", "Did the email <em>work?</em>", "Each campaign is compared with the customers assigned to receive no email."),
    "Targeting": ("03", "Four ways to <em>choose.</em>", "Compare mailing lists at the same contact limit. Uplift estimates which customers are more likely to buy because of the email."),
    "Budget": ("04", "What is a contact <em>worth?</em>", "Change the audience, mailing cost or margin to see when the campaign pays for itself."),
    "Evaluation": ("05", "How stable is the <em>ranking?</em>", "Compare model choices and see how the estimates change as the mailing list grows."),
    "Verification": ("06", "What could <em>go wrong?</em>", "Change who counts, or remove records from a copy of the experiment. The original results stay intact."),
}
if section == "Study":
    cover(R)
    footer(meta)
    st.stop()

if section == "Dashboard":
    show_dashboard(R, ROOT, folder, source)
    footer(meta)
    st.stop()

number, heading, deck = headings[section]
left, right = st.columns([3.3, 1], vertical_alignment="center")
with left:
    title(number + " / 07", section, heading, deck)
with right:
    campaign = st.selectbox(
        "Campaign", ["A", "B"], index=["A", "B"].index(meta["primary_campaign"]),
        key="campaign", persist_state="session", format_func=CAMPAIGN_LABEL.get
    )
arm = R["experiment"]["arms"][campaign]
tgt = R["targeting"][campaign]
paired = tgt["paired_uplift_vs_propensity"]
grid = R["budgets"][campaign]
names = ["random", "recent_buyers", "propensity", "uplift"]
options = {"uplift": "Uplift", "propensity": "Purchase propensity",
           "recent_buyers": "Recent buyers", "random": "Random selection", "none": "No email"}

if section == "Experiment":
    rates = arm["conversion_rate"]
    delta = arm["conversion_diff_pp"]
    count = arm["extra_purchases_per_10k"]
    note(f"{count:+.0f} per 10,000", f"Estimated change in buyers if everyone received campaign {campaign} instead of no email. The purchase rate changed from {pct(rates['control'])} to {pct(rates['arm'])}.")
    left, right = st.columns([1.2, 1], gap="large")
    with left:
        st.markdown("#### Purchase rate")
        bars = go.Bar(
            y=["No email", "Campaign " + campaign], x=[rates["control"], rates["arm"]],
            orientation="h", marker_color=[PAPER, RED], width=0.46,
            texttemplate="%{x:.2%}", textposition="outside", cliponaxis=False,
            hovertemplate="%{y}  %{x:.3%}<extra></extra>",
        )
        fig = go.Figure(bars)
        fig.update_xaxes(tickformat=".1%", range=[0, max(rates.values()) * 1.24])
        plot(fig, 180)
    with right:
        st.markdown("#### Assigned customers")
        table(["Group", "Assigned", "Buyers", "Rate"], [
            [label, f"{arm['assigned'][key]:,}", f"{arm['buyers'][key]:,}", pct(rates[key])]
            for key, label in [("control", "No email"), ("arm", "Campaign " + campaign)]
        ])
        st.caption("Customers who never visited still count in the purchase rate.")
    lo, hi = arm["conversion_ci_pp"]
    cards([("Difference", f"{delta:+.2f} pp"), (f"{level:.0%} interval", f"{lo:+.2f} to {hi:+.2f} pp"),
           ("Adjusted p-value", f"{arm['holm']['p_holm']:.2e}"), ("Decision", R["experiment"]["decisions"][campaign].capitalize())])
    st.caption("pp = percentage points. The two tests use Holm correction. The individual intervals are unadjusted.")
    st.markdown("#### Purchases, visits and spending")
    rows = pd.DataFrame(
        [
            {
                "Outcome": "Purchase (per assigned)",
                "Control": pct(arm["conversion_rate"]["control"]),
                "Email": pct(arm["conversion_rate"]["arm"]),
                "Difference": f"{arm['conversion_diff_pp']:+.2f} pp",
            },
            {
                "Outcome": "Visit (per assigned)",
                "Control": pct(arm["visit_rate"]["control"]),
                "Email": pct(arm["visit_rate"]["arm"]),
                "Difference": f"{arm['visit_diff_pp']:+.2f} pp",
            },
            {
                "Outcome": "Spend per assigned (USD)",
                "Control": f"${arm['spend_per_assigned']['control']:.3f}",
                "Email": f"${arm['spend_per_assigned']['arm']:.3f}",
                "Difference": f"${arm['spend_diff']['point']:+.3f}",
            },
        ]
    )
    table(rows.columns, rows.values.tolist())
    st.caption("Visits and spending are secondary outcomes. Their comparisons are exploratory.")
    with st.expander("Counts, intervals and adjusted p-values"):
        st.write(
            f"Purchase difference {level:.0%} Newcombe interval: "
            f"{arm['conversion_ci_pp'][0]:+.3f} to {arm['conversion_ci_pp'][1]:+.3f} pp "
            "(individual, unadjusted)."
        )
        st.write(
            f"Spend difference {level:.0%} bootstrap interval: "
            f"${arm['spend_diff']['ci'][0]:+.3f} to ${arm['spend_diff']['ci'][1]:+.3f} "
            f"({arm['spend_diff']['reps']} replicates)."
        )
        st.write(
            f"Test: {arm['test']['test']}, raw p = {arm['test']['p_value']:.2e}, "
            f"Holm-adjusted p = {arm['holm']['p_holm']:.2e} (family level "
            f"{R['experiment']['family_alpha']})."
        )

    with st.expander("All three groups"):
        st.dataframe(R["arm_summary"], hide_index=True, width="stretch")
    download(R["arm_summary"], "arms")
    with st.expander("Randomization and balance"):
        st.write(f"Allocation test p = {R['checks']['srm']['p_value']:.4f}")
        st.dataframe(R["checks"]["balance"], hide_index=True)
    with st.expander("Descriptive breakdown by prior channel"):
        st.dataframe(R["channel_summary"], hide_index=True)


elif section == "Verification":
    st.markdown("#### Who belongs in the denominator?")
    st.caption("Simulated example")
    ex = R["denominator"]["example"]
    tbl = pd.DataFrame(ex["rows"])
    tbl["per_assigned"] = tbl["per_assigned"].map(lambda v: f"{v * 100:.2f}%")
    tbl["per_visitor"] = tbl["per_visitor"].map(lambda v: f"{v * 100:.2f}%")
    counts_only = st.toggle("Count visitors only", key="denom", persist_state="session")
    show = tbl[
        ["group", "assigned", "visited", "purchased", "per_visitor" if counts_only else "per_assigned"]
    ].copy()
    show.columns = [
        "Group",
        "Assigned",
        "Visited",
        "Purchased",
        "Buyers / visitors" if counts_only else "Buyers / assigned",
    ]
    st.dataframe(show, hide_index=True, width="stretch")
    diff = ex["diff_visitor_pp"] if counts_only else ex["diff_assigned_pp"]
    st.metric("Email minus control", f"{diff:+.2f} pp")
    st.caption("The number of buyers stayed the same. We changed the denominator. " + ex["explanation"])

    actual = R["denominator"][campaign]
    current = actual["diff_visitor_pp" if counts_only else "diff_assigned_pp"]
    st.caption(f"Using that denominator on campaign {campaign} gives {current:+.2f} percentage points.")

    st.markdown("#### Simulate a data error in campaign A")
    st.caption(
        "Fixed A versus control stress test. Each example uses the first replicate at its selected severity."
    )
    scenarios = R["verification"]["examples"]
    faults = {
        "clean": "Original snapshot",
        "biased_removal": "Remove equal shares, prioritizing A buyers",
        "drop_from_A": "Drop assignments from A",
        "duplicate_buyers": "Duplicate buyers",
        "visitor_filter": "Remove some nonvisitors",
        "spend_erased": "Erase buyer receipts",
    }

    def reset():
        st.session_state.fault = "clean"
        st.session_state.severity = 0.0
        st.session_state.denom = False

    x, y, z = st.columns([2, 1, 1])
    fault = x.selectbox("Fault", list(faults), format_func=faults.get, key="fault", persist_state="session")
    levels = sorted({0.0, *(s["severity"] for s in scenarios)})
    severity = y.selectbox(
        "Share affected", levels, index=len(levels) - 1, key="severity", persist_state="session", format_func=lambda q: f"{q:.0%}"
    )
    z.button("Reset example", on_click=reset, key="reset")
    if fault == "clean" or not severity:
        st.caption("Original snapshot. No fault applied.")
    else:
        case = next(s for s in scenarios if s["fault"] == fault and s["severity"] == severity)
        st.warning("Damaged copy · " + case["reasons"])
        st.write(case["metric"])
        cards(
            [
                ("Original", f"{case['original_value']:+,.3f}"),
                ("Naive estimate", f"{case['affected_value']:+,.3f}"),
                ("Allocation test", "Flagged" if case["alloc_detected"] else "Passed"),
                ("Full check", "Blocked" if case["full_detected"] else "Passed"),
            ]
        )
        st.write(
            f"Decision if the checks were ignored · {case['clean_decision']} → {case['naive_decision']}"
        )
        if fault == "spend_erased":
            st.caption(
                "The naive calculation fills missing receipts with zero for a random mailing "
                "at the planned budget. Purchase counts remain valid."
            )
    conf = R["verification"]["confusion"]
    st.markdown("#### Detection on controlled examples")
    st.dataframe(
        [
            {"Check": label, **conf[key]}
            for key, label in [("allocation", "Allocation only"), ("full", "Full check")]
        ],
        hide_index=True,
    )
    st.caption(
        f"{conf['n_faulty']} injected faults and {conf['n_clean']} independent synthetic controls. "
        "The full check has a trusted snapshot from before the damage."
    )
    st.write(R["verification"]["unresolved_note"])
    with st.expander("Attribution and detection by severity"):
        st.dataframe([dict(fault=k, **v) for k, v in R["verification"]["attribution"].items()])
        st.dataframe(R["verification"]["by_severity"], hide_index=True)
        st.json(R["verification"]["decision_impact"])
    download(R["verification"]["by_severity"], "verification")

elif section == "Targeting":
    tgt = R["targeting"][campaign]
    pol = tgt["policies"]

    def gain10k(name, y="purchase"):
        return pol[name][f"{y}_gain_per_eligible"] * 10000

    labels = ["Random", "Recent buyers", "Purchase propensity", "Uplift"]
    fig = go.Figure(
        go.Bar(
            x=labels,
            y=[gain10k(n) for n in names],
            marker_color=[GREY, PAPER, "#ad9c86", RED], width=0.54, cliponaxis=False,
            text=[f"{gain10k(n):.1f}" for n in names],
            textposition="outside",
        )
    )
    fig.update_yaxes(title="Extra buyers per 10,000")
    fig.add_hline(y=0, line_color=GREY)
    plot(fig, 300)
    st.caption(
        f"Held-out estimate · extra purchases per 10,000 eligible at a {tgt['q']:.0%} budget, over "
        "emailing nobody. A model can find likely buyers who would have bought anyway."
    )
    st.markdown(
        f"**Uplift minus propensity** {paired['point'] * 10000:+.1f} per 10k "
        f"({level:.0%} paired interval {paired['ci'][0] * 10000:+.1f} to {paired['ci'][1] * 10000:+.1f}). "
        f"{paired['verdict']}"
    )
    if pol["uplift"]["low_evidence"] or pol["propensity"]["low_evidence"]:
        st.warning("Low evidence: fewer than 10 observed buyers support a targeted estimate.")

    st.dataframe(
        [
            {
                "Policy": label,
                "Extra purchases / 10k": round(gain10k(key), 2),
                "Interval / 10k": bounds(pol[key]["purchase_ci"], 10000),
                "Email buyers": pol[key]["buyers_campaign"],
                "Control buyers": pol[key]["buyers_control"],
                "Support": "Expectation"
                if key == "random"
                else "Low"
                if pol[key]["low_evidence"]
                else "Observed",
            }
            for key, label in zip(names, labels)
        ],
        hide_index=True,
        width="stretch",
    )
    st.markdown("#### Two rankings, one customer")
    st.write(f"The lists share {tgt['overlap']:,} of {tgt['k']:,} selected customers.")
    example = tgt["example"]
    if example:
        st.write(
            f"Prior channel **{example['channel']}** · Months since last purchase **{example['recency']}**"
        )
        cards(
            [
                ("Uplift rank", f"{example['uplift_rank']:,}"),
                ("Propensity rank", f"{example['propensity_rank']:,}"),
                ("Estimated change", f"{example['uplift'] * 100:+.2f} pp"),
                ("Predicted if emailed", f"{example['propensity']:.2%}"),
            ]
        )
        st.caption(
            "The first ranking estimates a difference for similar customers. The second scores "
            "purchase likelihood under email. These models are fitted separately."
        )
        if st.toggle("Reveal recorded outcome", key=f"reveal_{campaign}"):
            st.write(
                f"Actual assignment {example['arm']} · {'Purchased' if example['purchased'] else 'No purchase'}. "
                "Only one potential outcome was observed."
            )
    else:
        st.info("The lists have identical membership at this capacity.")

elif section == "Budget":
    plan = meta["planning"]
    x, y, z = st.columns(3)
    audience = x.number_input(
        "Projected audience", min_value=0, value=int(plan["audience"]), step=1000, key="audience", persist_state="session"
    )
    cost = y.number_input(
        "Cost per email (USD)",
        min_value=0.0,
        value=float(plan["cost_per_email"]),
        step=0.01,
        format="%.3f",
        key="cost", persist_state="session",
    )
    margin = z.slider("Gross margin (%)", 0, 100, round(100 * plan["margin"]), key="margin", persist_state="session") / 100
    x, y = st.columns([2, 1])
    shares = [row["q"] for row in grid]
    share = x.select_slider(
        "Contact share", shares, value=meta["capacity"], format_func=lambda q: f"{q:.0%}", key="budget", persist_state="session"
    )
    strategy = y.selectbox("Strategy", list(options), format_func=options.get, key="strategy", persist_state="session")
    scenario = next(row for row in grid if row["q"] == share)
    projections = {
        key: project(scenario["policies"][key], 0 if key == "none" else share, audience, cost, margin)
        for key in options
    }
    current = projections[strategy]
    price = current["break_even_cost"]
    cards(
        [
            ("Contacts", f"{current['contacts']:,}"),
            ("Incremental spend", f"${current['incremental_spend']:,.2f}"),
            ("Contact cost", f"${current['contact_cost']:,.2f}"),
            ("Net contribution", f"${current['net_contribution']:,.2f}"),
            ("Break-even per email", "N/A" if price is None else f"${price:.3f}"),
        ]
    )
    st.write(f"**{level:.0%} interval for net contribution** · {bounds(current['net_ci'])} USD")
    if price is not None and price < 0:
        st.warning("Estimated incremental margin is already negative before contact costs.")
    if current["contacts"] and scenario["policies"][strategy]["low_evidence"]:
        st.warning("Too few observed buyers for a reliable ranking comparison.")
    st.caption(
        f"Simulation using {scenario['N']:,} held-out customers. Audience, price and margin are assumptions. "
        "Changing the budget is exploratory. The no-email comparison always has zero contacts."
    )
    rows = [
        {
            "Policy": options[key],
            "Contacts": econ["contacts"],
            "Net (USD)": round(econ["net_contribution"], 2),
            "Lower (USD)": round(econ["net_ci"][0], 2),
            "Upper (USD)": round(econ["net_ci"][1], 2),
        }
        for key, econ in projections.items()
    ]
    table(list(rows[0]), [[r["Policy"], f"{r['Contacts']:,}", *[f"{v:,.2f}" for v in list(r.values())[2:]]] for r in rows],
          emphasis=options[strategy])
    download(
        [
            dict(
                row,
                campaign=campaign,
                audience=audience,
                contact_share=share,
                cost_per_email=cost,
                margin=margin,
            )
            for row in rows
        ],
        "budget",
    )

elif section == "Evaluation":
    note(f"{tgt['q']:.0%} budget", "Uplift vs purchase probability. " + paired["verdict"])
    fig = go.Figure()
    for key, color in zip(
        ("uplift", "propensity", "recent_buyers", "random"), (RED, "#beab8a", PAPER, GREY)
    ):
        fig.add_scatter(
            x=[100 * b["q"] for b in grid],
            y=[10000 * b["policies"][key]["purchase_gain_per_eligible"] for b in grid],
            mode="lines+markers",
            name=options[key],
            line=dict(color=color, dash="dot" if key == "random" else "solid"),
        )
    fig.add_vline(x=100 * tgt["q"], line_dash="dash", line_color=GREY)
    fig.update_xaxes(title="Customers contacted (%)")
    fig.update_yaxes(title="Extra purchases / 10k")
    plot(fig, 390)
    st.caption(
        f"The dashed line marks the validation budget. Intervals use "
        f"{meta['plan']['inference']['bootstrap_replicates']:,} paired resamples within arms. "
        "The models stay fixed, so the intervals exclude retraining uncertainty."
    )
    chosen, resp, q = tgt["selection"], tgt["response_metrics"], tgt["qini"]
    st.markdown("#### Model choices on validation")
    st.dataframe(
        [
            {
                "Family": family.title(),
                "Candidate": label,
                "Gain / 10k": round(value * 10000, 2),
                "Selected": label == chosen[family + "_chosen"],
            }
            for family in ("propensity", "uplift")
            for label, value in chosen[family + "_val_gain"].items()
        ],
        hide_index=True,
    )
    st.caption(
        "Average precision and Brier score use the selected response model on its email arm. "
        "Qini and AUUC use campaign and control rows only."
    )
    cards(
        [
            ("Average precision", f"{resp['average_precision']:.4f}"),
            ("Brier", f"{resp['brier']:.5f}"),
            ("Qini area", f"{q['qini_coefficient']:.2f}"),
            ("AUUC", f"{q['auuc']:.2f}"),
        ]
    )
    with st.expander("Qini curve and experiment settings"):
        fig = go.Figure()
        for key, color in [("curve", RED), ("random", GREY)]:
            fig.add_scatter(
                x=[100 * f for f in q["fraction"]],
                y=q[key],
                name=key.title(),
                mode="lines",
                line=dict(color=color),
            )
        fig.update_xaxes(title="Pairwise population contacted (%)")
        fig.update_yaxes(title="Cumulative Qini gain")
        plot(fig)
        st.caption(
            "Qini integrates excess gain above random. AUUC integrates cumulative uplift. "
            "Both use fractions from zero to one without perfect-model normalization."
        )
        st.dataframe(meta["split_counts"], hide_index=True)
        st.json(meta)
    download(
        [
            dict(
                campaign=campaign,
                q=b["q"],
                policy=key,
                gain_per_10k=10000 * v["purchase_gain_per_eligible"],
                low_per_10k=v["purchase_ci"][0] * 10000,
                high_per_10k=v["purchase_ci"][1] * 10000,
            )
            for b in grid
            for key, v in b["policies"].items()
            if key in names
        ],
        "comparison",
    )

footer(meta)
